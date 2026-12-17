package parse

// 脚本模式定解释器：按后缀查配置里的映射，命中就用它；没命中回退到命令解释器，
// 并把「这个后缀没配到」记成纸上一条事实——闸门据此问那一句「继续用 bash 吗」。
//
// 为什么回退要问一句：后缀五花八门，用户没配到的（.bin 之类）也得能跑，但「没配却照样
// 按某个解释器跑」这件事要让用户知情、点头，免得跑错了还不知道（老版 2026-10-07 定）。
//
// 上传／下载／改密不参与：它们各自的中间命令另有固定形态，配置随意改会把那些写死的命令
// 弄失效。所以那三支的解释器是空串。

import (
	"path/filepath"
	"strings"

	"sshfleet/internal/contract"
)

// interpreterFor 定本次执行用的解释器，以及「回退时那个后缀」。
//
// 后缀按**本机**规则取（`filepath.Ext`）：脚本是本地文件，Windows 上 `D:\a\b.sh` 的最后
// 一段是 `b.sh`。用 POSIX 的 `path.Ext` 会拿整条 `D:\a\b.sh` 当最后一段——那一段里没有点
// 就直接判成「没有后缀」，静默回退。
//
// 比较忽略大小写：配置加载时键已归一成小写，这里把取到的后缀也转小写。
func interpreterFor(scriptPath, commandInterpreter string, table map[string]string) (interpreter, fallbackExt string) {
	if scriptPath == "" {
		return "", ""
	}
	ext := filepath.Ext(scriptPath)
	if ext != "" {
		if v, ok := table[strings.ToLower(ext)]; ok {
			return v, ""
		}
	}
	return commandInterpreter, ext
}

// scriptBody 脚本正文的整备：剥 UTF-8 BOM、去掉整块首尾空白。
//
// BOM 不剥会跟着内容进远端 bash：第一行变成带 BOM 的命令，bash 报
// "No such file or directory"、那一行废掉（清单侧同口径）。
//
// 只做一次：危险检测、长度判据与实际下发读的都是这一份，两处各整备一次就会算出不同的长度。
func scriptBody(data []byte) string {
	return strings.TrimSpace(strings.TrimPrefix(string(data), "\ufeff"))
}

// scriptFacts 量开跑前那三条判据要的事实：空、字节数、最外层 return。
//
// 量一次写进纸，闸门照它拒——闸门不下结论，也不回头读脚本文件。解释器不属 shell 家族时，
// 「空」只判去掉空白，`return` 一条不适用（如实记假）。
func scriptFacts(body, interpreter string, limitBytes int) contract.ScriptFacts {
	shell := isShellFamily(interpreter)
	return contract.ScriptFacts{
		Empty:      scriptEmpty(body, shell),
		Bytes:      len(body),
		LimitBytes: limitBytes,
		TopReturn:  shell && topLevelReturn(body),
	}
}

// scriptEmpty 判「这份正文没有一条命令要跑」。
//
// 非 shell 家族只判「去掉空白后为空」：注释符号各家不同（#、//、--…），替别家认一种会认错。
func scriptEmpty(body string, shell bool) bool {
	if !shell {
		return strings.TrimSpace(body) == ""
	}
	for _, line := range strings.Split(body, "\n") {
		trimmed := strings.TrimSpace(line)
		if trimmed != "" && !strings.HasPrefix(trimmed, "#") {
			return false
		}
	}
	return true
}

// topLevelReturn 扫正文里花括号深度 0 处的 `return`（ADR-0075 决定 7）。
//
// 认定的位置：`return` 前面是行首、`;`、`&&`、`||`、`|`、`(`、`then`、`do`、`else` 之一，
// 且它所在处的花括号深度是 0。函数体里的（深度 ≥ 1）不算，`grep return 文件` 这种参数位置
// 也不算——它前面是一个词加空格，不在那张表里。
//
// 这是**尽力**的判定：引号里、`#` 注释里、here-doc 里的不认（here-doc 里那种会被误拦，
// 提示里给的绕法是上传后用 `-c` 执行），`eval 'return 1'` 出来的也认不出。
func topLevelReturn(body string) bool {
	depth := 0
	for i := 0; i < len(body); i++ {
		switch body[i] {
		case '\\':
			i++ // 转义：下一个字符原样吞掉
		case '\'':
			i = skipQuoted(body, i, '\'')
		case '"':
			i = skipQuoted(body, i, '"')
		case '#':
			// 注释只在词首成立：`${#s}` 里那个 # 前面是 `{`，不是注释。
			if i == 0 || isSpaceByte(body[i-1]) || body[i-1] == '\n' {
				for i < len(body) && body[i] != '\n' {
					i++
				}
			}
		case '{':
			depth++
		case '}':
			if depth > 0 {
				depth--
			}
		case 'r':
			if depth == 0 && isReturnWord(body, i) && returnMayStartHere(body, i) {
				return true
			}
		}
	}
	return false
}

// skipQuoted 从开引号走回闭引号（找不到就走到末尾）。
func skipQuoted(body string, i int, quote byte) int {
	for j := i + 1; j < len(body); j++ {
		if body[j] == '\\' && quote == '"' {
			j++
			continue
		}
		if body[j] == quote {
			return j
		}
	}
	return len(body) - 1
}

// isReturnWord 判 body[i:] 是不是一个独立的 `return`：前面不是词字符，后面也不是。
func isReturnWord(body string, i int) bool {
	const word = "return"
	if i+len(word) > len(body) || body[i:i+len(word)] != word {
		return false
	}
	if i > 0 && isWordByte(body[i-1]) {
		return false
	}
	return i+len(word) == len(body) || !isWordByte(body[i+len(word)])
}

// returnMayStartHere 判 `return` 前面那一处是不是「一条命令的开头」。
func returnMayStartHere(body string, i int) bool {
	j := i - 1
	for j >= 0 && isSpaceByte(body[j]) {
		j--
	}
	if j < 0 {
		return true
	}
	switch body[j] {
	case '\n', ';', '|', '&', '(':
		return true
	}
	end := j + 1
	for j >= 0 && isWordByte(body[j]) {
		j--
	}
	switch body[j+1 : end] {
	case "then", "do", "else":
		return true
	}
	return false
}

func isSpaceByte(c byte) bool { return c == ' ' || c == '\t' || c == '\r' }

func isWordByte(c byte) bool {
	return c == '_' || (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
}
