package parse

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"sshfleet/internal/contract"
	"sshfleet/internal/credential"
	"sshfleet/internal/criterion"
	"sshfleet/internal/mask"
	"sshfleet/internal/message"
)

// 逐台补全：清单那一行 → 一台能连的机器。
//
// 两遍，次序照老版：
//  1. **凭据预检**：先把每行的密码／口令按加密开关解出来。所有行的凭据一次校验完，
//     有一处不对就整批不往下走——凭据错了，后面补出来的端口、用户名都没有意义。
//  2. **逐行补全**：IP、端口、用户名、密码按「清单优先、配置兜底」补齐，毛病一次收齐再报。
//
// 私钥只带走路径，正文与口令到执行站认证那一步再读（那里才用得上 SSH 库）；
// 老版在清单这一步就验 PEM，两版的差别记在 06 号单的 Comments 里。
// 改密模式的新密码也从清单第 5 列逐行解出，同样在预检里一次校验完。

// nodeColumns 清单的列语义：1 IP、2 端口、3 用户名、4 登录材料（密码登录＝密码、密钥登录＝
// 私钥路径）、5 su 目标账号（改密时＝新密码）、6 su 目标口令、7 私钥口令。
//
// 判据是「常用在前、稀有殿后」：前六列是常用面，第 7 列只服务「密钥登录且私钥带口令」。
const nodeColumns = 7

// rowCred 一行预检出来的凭据。
//
// 配置里那几个默认值也放在这里：它们与逐行解出来的值走同一条路（加密开着时要先解），
// 放在同一格里，逐行补全时不必再判断「这个值解过没有」。
type rowCred struct {
	password        string
	newPassword     string
	keyPass         string
	suPass          string
	defaultPassword string
	configKeyPass   string
	configSuPass    string
}

// buildNodes 把清单补成一台台的机器。返回节点与「起不来」。
//
// useKey 定第 4 列的分义（密钥登录＝私钥路径，密码登录＝密码），su 定要不要补 su 账号与口令，
// mode 定第 5 列在改密时按新密码读。它们都是「这次怎么跑」的一部分，所以由调用方给，
// 不在这里回看命令行。
func buildNodes(rows [][]string, cfg *settings, mode contract.Mode, useKey, su bool) ([]contract.Node, *contract.CannotStart) {
	return buildNodesAt(rows, nil, cfg, mode, useKey, su)
}

// buildNodesAt 同 buildNodes；lines 是每条数据行的物理行号，缺省（nil）时按数据行从 1 起。
func buildNodesAt(rows [][]string, lines []int, cfg *settings, mode contract.Mode, useKey, su bool) ([]contract.Node, *contract.CannotStart) {
	creds, fail := precheckCredentials(rows, lines, cfg, mode, useKey, su)
	if fail != nil {
		return nil, fail
	}

	var (
		nodes []contract.Node
		bad   []contract.CannotStartRow
	)
	for idx, raw := range rows {
		row := padRow(raw)
		lineNo := rowLine(lines, idx)
		ip := strings.TrimSpace(row[0])

		var rowErrs []contract.CannotStartReason
		if ip == "" {
			rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowIPMissing})
		} else if !criterion.IsIPv4(ip) {
			rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowIPBad})
		}

		port, portBad := resolvePort(strings.TrimSpace(row[1]), cfg.account.Port)
		if portBad {
			rowErrs = append(rowErrs, contract.CannotStartReason{
				Kind:  contract.CannotStartRowPortBad,
				Value: strings.TrimSpace(row[1]),
			})
		}

		user, userBad := resolveUser(strings.TrimSpace(row[2]), cfg.account.User)
		if userBad {
			rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowUserMissing})
		}

		// 第 4 列按 -k 分义：密钥登录时是私钥路径（清单第 4 列 > 配置 credential.key）；
		// 密码登录时是这一台的密码（清单第 4 列 > 配置 account.password）。
		keyPath := ""
		password := ""
		if useKey {
			keyPath = strings.TrimSpace(row[3])
			if keyPath == "" {
				keyPath = cfg.credentialCfg.Key
			}
			if keyPath == "" {
				rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowKeyMissing})
			}
		} else {
			password = creds[idx].password
			if password == "" {
				if cfg.account.Password == "" {
					rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowPasswordMissing})
				} else {
					password = creds[idx].defaultPassword
				}
			}
		}

		// 私钥口令只与**清单里那个私钥**成对；私钥取自配置时它不参与。
		keyPass := ""
		if keyPath != "" {
			if keyPath == strings.TrimSpace(row[3]) {
				keyPass = creds[idx].keyPass
			} else {
				keyPass = creds[idx].configKeyPass
			}
		}

		// su 账号与口令：账号逐台不同，只有清单第 5 列这一处（第 6 列 > 配置 credential.su_password）。
		// 不发 --su 的这一趟不判这两列。
		suUser, suPass := "", ""
		if su {
			suUser = strings.TrimSpace(row[4])
			if suUser == "" {
				rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowSuUserMissing})
			} else if suUserBad(suUser) {
				// 以 `-` 开头会被 su 当成选项；含空白说明这一格被拆成了两段。
				rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowSuUserBad, Value: suUser})
			}

			suPass = creds[idx].suPass
			if suPass == "" {
				if cfg.credentialCfg.SuPassword == "" {
					rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowSuPasswordMissing})
				} else {
					suPass = creds[idx].configSuPass
				}
			}
			// 口令按行送进 stdin：里面有换行，后半截会被当正文（ADR-0073 决定 1）。
			if strings.ContainsAny(suPass, "\r\n") {
				rowErrs = append(rowErrs, contract.CannotStartReason{Kind: contract.CannotStartRowSuPasswordNewline})
			}
		}

		if len(rowErrs) > 0 {
			bad = append(bad, contract.CannotStartRow{Line: lineNo, IP: ip, Items: rowErrs})
			continue
		}

		nodes = append(nodes, contract.Node{
			IP:          ip,
			Port:        strconv.Itoa(port),
			User:        user,
			Password:    password,
			NewPassword: creds[idx].newPassword,
			Key:         keyPath,
			KeyPassword: keyPass,
			SuUser:      suUser,
			SuPassword:  suPass,
		})
	}

	if len(bad) > 0 {
		return nil, cannotStartReason("nodelist", contract.CannotStartReason{
			Kind: contract.CannotStartNodeRows,
			Rows: bad,
		})
	}
	return nodes, nil
}

// manifestFactsOf 读清单时一次汇总每列的角色、填写状态与本次要遮的列。
//
// 只装汇总事实：每格去掉空白后非空算有值；用不到的列若任一行有值记作「用不到却有值」。
func manifestFactsOf(rows [][]string, mode contract.Mode, useKey, su bool) contract.ManifestFacts {
	roles := manifestColumnRoles(mode, useKey, su)

	var filled [nodeColumns]int
	for _, raw := range rows {
		row := padRow(raw)
		for i := 0; i < nodeColumns; i++ {
			if strings.TrimSpace(row[i]) != "" {
				filled[i]++
			}
		}
	}

	facts := contract.ManifestFacts{Columns: make([]contract.ManifestColumn, nodeColumns)}
	for i := 0; i < nodeColumns; i++ {
		fill := contract.ColumnFillEmpty
		if filled[i] > 0 {
			switch {
			case roles[i] == contract.ColumnRoleNone:
				fill = contract.ColumnFillUnusedFilled
			case filled[i] == len(rows):
				fill = contract.ColumnFillFull
			default:
				fill = contract.ColumnFillPartial
			}
		}
		facts.Columns[i] = contract.ManifestColumn{Role: roles[i], Fill: fill}
	}
	facts.MaskColumns = maskColumnsFor(mode)
	return facts
}

// maskColumnsFor 是本次按凭据遮的列下标：改密模式多第 5 列新密码，其余模式第 5 列是 su 账号不遮。
func maskColumnsFor(mode contract.Mode) []int {
	if mode == contract.ModePasswd {
		return []int{3, 4, 5, 6}
	}
	return []int{3, 5, 6}
}

// manifestColumnRoles 按模式与开关给出一份清单七列的角色表。
func manifestColumnRoles(mode contract.Mode, useKey, su bool) [nodeColumns]contract.ColumnRole {
	var roles [nodeColumns]contract.ColumnRole
	roles[0] = contract.ColumnRoleIP
	roles[1] = contract.ColumnRolePort
	roles[2] = contract.ColumnRoleUser
	if useKey {
		roles[3] = contract.ColumnRoleKeyPath
	} else {
		roles[3] = contract.ColumnRoleLoginPassword
	}
	switch {
	case mode == contract.ModePasswd:
		roles[4] = contract.ColumnRoleNewPassword
	case su:
		roles[4] = contract.ColumnRoleSuUser
	}
	if su {
		roles[5] = contract.ColumnRoleSuPassword
	}
	if useKey {
		roles[6] = contract.ColumnRoleKeyPassword
	}
	return roles
}

// slotRole 是一列按位置对应的固定角色，供「本次用不到」的提示称呼那一列。
func slotRole(i int) contract.ColumnRole {
	switch i {
	case 4:
		return contract.ColumnRoleSuUser
	case 5:
		return contract.ColumnRoleSuPassword
	case 6:
		return contract.ColumnRoleKeyPassword
	}
	return contract.ColumnRoleNone
}

// rowLine 取第 idx 条数据行的物理行号；没有行号表时退回数据行序号（从 1 数）。
func rowLine(lines []int, idx int) int {
	if idx >= 0 && idx < len(lines) && lines[idx] > 0 {
		return lines[idx]
	}
	return idx + 1
}

// unusedColumnNotices 把本次用不到却写了值的列转成提示事实。
//
// 按列各生成一条，带行号与用不到的原因；第 7 列没加 -k 仍归 NoKey，其余看模式定原因。
func unusedColumnNotices(rows [][]string, facts contract.ManifestFacts, mode contract.Mode) []contract.Notice {
	return unusedColumnNoticesAt(rows, nil, facts, mode)
}

// unusedColumnNoticesAt 同 unusedColumnNotices；lines 是每条数据行的物理行号。
func unusedColumnNoticesAt(rows [][]string, lines []int, facts contract.ManifestFacts, mode contract.Mode) []contract.Notice {
	var out []contract.Notice
	for i, col := range facts.Columns {
		if col.Role != contract.ColumnRoleNone || col.Fill != contract.ColumnFillUnusedFilled {
			continue
		}
		var rowNos []int
		for idx, raw := range rows {
			if strings.TrimSpace(padRow(raw)[i]) != "" {
				rowNos = append(rowNos, rowLine(lines, idx))
			}
		}
		role := slotRole(i)
		cause := contract.UnusedByMode
		switch {
		case i == 6:
			cause = contract.UnusedNoKey
		case mode == contract.ModeCommand || mode == contract.ModeScript:
			cause = contract.UnusedNoSu
		}
		out = append(out, contract.Notice{
			Kind:   contract.NoticeUnusedColumn,
			Column: i + 1,
			Role:   role,
			Cause:  cause,
			Rows:   rowNos,
		})
	}
	return out
}

// suUserBad 账号名里 su 认不了的东西：以 `-` 开头（会被当选项）、含空白（这一格被拆成了两段）。
// 内部的 `\r`／`\n` 也算：账号会整段落进 `su - -s /bin/sh '账号'`，带换行的那一格
// 到了目标机只会报「账号不存在」，不如在开跑前点明是这一列写坏了。
func suUserBad(name string) bool {
	return strings.HasPrefix(name, "-") || strings.ContainsAny(name, " \t\r\n")
}

// precheckCredentials 第一遍：把每一行与配置里的密码／口令解成明文，一处不对就整批停。
//
// 只解这一趟真会用到的格子：密码登录才解第 4 列（密钥登录时那一格是私钥路径，永远明文），
// 密钥登录才解第 7 列，加了 `--su` 才解第 6 列，改密才解第 5 列新密码。用不到的格子写着
// 密文文件名也不该拦下这一趟。
//
// 报错格式照老版：先一句「CSV凭据预检查失败，共 N 处错误：」，再一行一处。
// 回显的值像路径就原样给（排查要看的就是它），不像路径的遮起来——加密刚打开时清单常
// 还是明文密码，而这段字要进终端与工具日志。
func precheckCredentials(rows [][]string, lines []int, cfg *settings, mode contract.Mode, useKey, su bool) ([]rowCred, *contract.CannotStart) {
	creds := make([]rowCred, len(rows))
	passwd := mode == contract.ModePasswd

	defaultPassword, defErr := resolveSecret(cfg.account.Password, cfg)
	configKeyPass, confErr := resolveSecret(cfg.credentialCfg.KeyPassword, cfg)
	configSuPass, suErr := resolveSecret(cfg.credentialCfg.SuPassword, cfg)

	var bad []contract.CannotStartRow
	for idx, raw := range rows {
		row := padRow(raw)
		lineNo := rowLine(lines, idx)
		creds[idx].defaultPassword = defaultPassword
		creds[idx].configKeyPass = configKeyPass
		creds[idx].configSuPass = configSuPass

		var items []contract.CannotStartReason
		if passwd {
			rawNew := row[4]
			switch {
			case strings.TrimSpace(rawNew) == "":
				items = append(items, contract.CannotStartReason{Kind: contract.CannotStartRowNewPasswordMissing})
			default:
				plain, err := resolveSecret(rawNew, cfg)
				if err != nil {
					items = append(items, credItem("第 5 列新密码", rawNew, err))
					break
				}
				if kind := passwdShapeProblem(plain); kind != "" {
					items = append(items, contract.CannotStartReason{Kind: kind})
					break
				}
				creds[idx].newPassword = plain
			}
		}

		if !useKey {
			creds[idx].password = resolveCredential(row[3], cfg, "密码", &items)
		}
		if useKey {
			creds[idx].keyPass = resolveCredential(row[6], cfg, "私钥口令", &items)
		}
		if su {
			creds[idx].suPass = resolveCredential(row[5], cfg, "su 口令", &items)
		}
		if len(items) > 0 {
			bad = append(bad, contract.CannotStartRow{Line: lineNo, IP: row[0], Items: items})
		}
	}

	// 配置里的默认密码只在有人真的用它时才报错（清单每行都写了密码就不必管它）。
	if needsDefault(rows, useKey) && defErr != nil {
		bad = append(bad, configRow(contract.CannotStartRowCredConfigPassword, defErr))
	}
	// 配置里那两格兜底凭据同理：这一趟用不到，它解不开也不该拦下整批。
	if needsConfigKeyPass(rows, useKey) && confErr != nil {
		bad = append(bad, configRow(contract.CannotStartRowCredConfigKeyPassword, confErr))
	}
	if needsConfigSuPass(rows, su) && suErr != nil {
		bad = append(bad, configRow(contract.CannotStartRowCredConfigSuPassword, suErr))
	}

	if len(bad) > 0 {
		return nil, cannotStartReason("nodelist", contract.CannotStartReason{
			Kind: contract.CannotStartCredRows,
			Rows: bad,
		})
	}
	return creds, nil
}

// resolveCredential 把一格凭据解成明文；判空看去空白后的值，送出去的是原值：
// 口令首尾的空格也是口令的一部分。解不开时往 items 里追加一条按行报错。
func resolveCredential(raw string, cfg *settings, field string, items *[]contract.CannotStartReason) string {
	if strings.TrimSpace(raw) == "" {
		return ""
	}
	plain, err := resolveSecret(raw, cfg)
	if err != nil {
		*items = append(*items, credItem(field, raw, err))
		return ""
	}
	return plain
}

// needsDefault 有没有哪一行要靠配置里的默认密码（密码登录、清单第 4 列留空）。
//
// 密钥登录的那一趟不吃默认密码：第 4 列那时装的是私钥路径。
func needsDefault(rows [][]string, useKey bool) bool {
	if useKey {
		return false
	}
	for _, raw := range rows {
		row := padRow(raw)
		if strings.TrimSpace(row[3]) == "" {
			return true
		}
	}
	return false
}

// needsConfigKeyPass 这一趟会不会用到配置里的私钥口令：密钥登录，且有一行的第 7 列留空。
func needsConfigKeyPass(rows [][]string, useKey bool) bool {
	if !useKey {
		return false
	}
	for _, raw := range rows {
		if strings.TrimSpace(padRow(raw)[6]) == "" {
			return true
		}
	}
	return false
}

// needsConfigSuPass 这一趟会不会用到配置里的 su 口令：带 `--su`，且有一行的第 6 列留空。
func needsConfigSuPass(rows [][]string, su bool) bool {
	if !su {
		return false
	}
	for _, raw := range rows {
		if strings.TrimSpace(padRow(raw)[5]) == "" {
			return true
		}
	}
	return false
}

// credItem 凭据预检里的一条：`<哪一格>文件<哪一处不对> → <回显> (<系统原文>)`。
//
// 三种不对分开说——它们的下一步不是一件事：文件不在、解不开、读不了。回显像路径就原样给
// （排查要看的就是它），不像路径的遮起来：加密刚打开时清单常还是明文密码，而这段字要进
// 终端与工具日志。
func credItem(field, raw string, err error) contract.CannotStartReason {
	shown := raw
	if !strings.ContainsAny(raw, `/\`) {
		shown = mask.Secret(raw)
	}
	item := contract.CannotStartReason{
		Kind:  credKind(err),
		Place: field,
		Value: shown,
	}
	// 系统那句原因照原样带出来：只说「不存在」会把「没权限」也说成不存在（ADR-0025 决定 6）。
	var pe *fs.PathError
	if errors.As(err, &pe) {
		item.Origin = pe.Err.Error()
	}
	return item
}

// configRow 是配置级的那两条：不挂在清单某一行上，所以在屏上没有行号前缀。
func configRow(kind contract.CannotStartKind, err error) contract.CannotStartRow {
	return contract.CannotStartRow{Items: []contract.CannotStartReason{{Kind: kind, Origin: err.Error()}}}
}

// credKind 把凭据包的失败归到三条里的一条。
//
// 老版把凭据失败分成一串码，这里只留这一阶段真会撞上的三种：文件不在、读不了、
// 解不开（含主密钥没读到——它和解不开是同一个下一步：先去看主密钥）。
func credKind(err error) contract.CannotStartKind {
	switch {
	case errors.Is(err, os.ErrNotExist):
		return contract.CannotStartRowCredMissing
	case errors.Is(err, credential.ErrKeyMissing), errors.Is(err, credential.ErrBadCipher):
		return contract.CannotStartRowCredBadCipher
	default:
		return contract.CannotStartRowCredUnreadable
	}
}

// resolveSecret 把一个凭据位置解释成明文。
//
// 加密关着：那一格就是密码本身，原样交回（不修剪空白——本程序不替使用者改凭据）。
// 加密开着：那一格是密文文件的路径；相对名先拼 `secret_dir`（只服务清单第 4 列密码登录时、
// 第 5 列改密新密码时、第 6、7 列与配置里的凭据字段，别处不用它），再交给凭据包解。
func resolveSecret(raw string, cfg *settings) (string, error) {
	if !cfg.credentialCfg.Encrypt {
		return raw, nil
	}
	path := strings.TrimSpace(raw)
	if path == "" {
		return "", nil
	}
	if !filepath.IsAbs(path) {
		if cfg.account.SecretDir == "" {
			return "", errNoSecretDir
		}
		path = filepath.Join(cfg.account.SecretDir, path)
	}
	return credential.Secret(path, true)
}

// errNoSecretDir 写的是相对名、配置里却没有 secret_dir：这是配置缺项，不是这一行的写法问题。
// 那句话住 `message`，这里只留一个能认出「是这一种」的值。
var errNoSecretDir = errors.New(message.CredentialRelativeWithoutSecretDir())

// padRow 把短行列补到七列：缺的列按空值处理，由各自的补全规则去兜底；多出来的列丢掉。
func padRow(row []string) []string {
	out := make([]string, nodeColumns)
	copy(out, row)
	return out
}

// resolvePort 端口补全：清单第 2 列 > 配置 account.port。
//
// 只认纯数字、1-65535；配置侧的范围由读配置那一步保证。
func resolvePort(raw string, defaultPort int) (int, bool) {
	if raw != "" {
		v, err := strconv.Atoi(raw)
		if err != nil || !criterion.AllDigits(raw) || v < 1 || v > 65535 {
			return 0, true
		}
		return v, false
	}
	return defaultPort, false
}

// resolveUser 用户名补全：清单第 3 列 > 配置 account.user。
func resolveUser(raw, defaultUser string) (string, bool) {
	if raw != "" {
		return raw, false
	}
	if defaultUser != "" {
		return defaultUser, false
	}
	return "", true
}
