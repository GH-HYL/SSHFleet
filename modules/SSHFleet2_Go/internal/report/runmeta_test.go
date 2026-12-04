package report

import (
	"encoding/base64"
	"reflect"
	"testing"

	"sshfleet2/internal/contract"
)

// 这一串由 internal/parse 封出来（那边的 runmeta_test.go 拿同一串比「封出来是不是它」）。
// 这一侧比的是「这串能不能开回同一份内容」——两处密钥或格式一漂，必有一侧红。
const runMetaVector = "ARMJAw/HpBLHcCrKV+2Ort1bx2JVFzHoxzPxvcAsHDbuZWaYygYM7daO1PKY7qCpyIT5bzmGnwt8Woj7tb1dA5PiQBnDbZtYcnR0kCJk8PX+26NanE6Kczq0MhAXBntIdg16zo4PqUV0LYkDKGGF+fLyrkJJqrp1EMPCHJnBhLn1DZ0g3tMeT/w0VX1F94HhOAqujA/lIczVMbQYhVaxlXrB1RKxSGvjDy37h1+jaRqEsc7foSuIaimHV3chsbydVbgmmxAGa5fmM5BzxTk7nOad+w6WYh8Oi5tCz9TmV+mEKYQpZugx2LrtyDIvSEcLT8XaEzcPg9mzEGcXd/jhS8gg8HNqMYlN4x1bVw8unCxQPXC5RKMyXco42f2pszA="

func TestOpenRunMetaFromRecordedVector(t *testing.T) {
	sealed, err := base64.StdEncoding.DecodeString(runMetaVector)
	if err != nil {
		t.Fatalf("样本本身解不开：%v", err)
	}
	got, reason, bad := openRunMeta(contract.RunMeta(sealed))
	if bad {
		t.Fatalf("开不开：%s", reason.Kind)
	}
	want := contract.RunMetaBody{
		Argv:              []string{"sshfleet2", "-f", "nodes.csv", "-c", "uptime"},
		Mode:              contract.ModeCommand,
		Command:           "uptime",
		Answers:           []contract.Answer{{Value: "y", Triggers: []string{"continue"}}},
		TimeoutConnect:    10,
		TimeoutExecute:    60,
		ShowCategoryTips:  true,
		ErrorKeywordsPath: "config/keywords_error.conf",
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("开出来的内容不对\n got=%+v\nwant=%+v", got, want)
	}
}

// 加密开关开着的那一版：报告站靠这一格判「遮不遮」（开着时凭据格是密文文件路径）。
// 这一串由 internal/parse 的 `TestSealRunMetaEncryptedVectorMatches` 封出来。
const runMetaEncryptedVector = "ATxnLo0Vf9ieLGvTrUxXSyrKB8trjLOYwX+WJHbVB+2HZ57Spu8s+i//EREZv8coNaH8mu7y81swvBkUeuLLguLcqIynJqbWJ80crZTwemH6rHER3wUbQ61qG4Z/PQpk8fTcgNGoQYHW43srNlAAFkP9ekgk4IBW30Dv0UJGAqnDYt/n3kXUfxHEcUilqmTUfPIAQO6ptU4qvab3WqrWxcP4l9JHJ3HS1w8MdEd9mje0dKi7idP9Rw2YQWHRZ0JDS8njfa1fpJLLYPRsnL6Xpw08KPB1J9Q16FrGgYh4eERZmeK/tWn0e81SKYzVPkosugSZ2jPSO/zA3RRNfrvPjT91tuD+fNidbZa0s+dsBMjId2W8gCs1uZBHrIo5PFqWKcr8d/P/ey4q6eJMATPPKA=="

func TestOpenRunMetaCarriesEncryptedFlag(t *testing.T) {
	sealed, err := base64.StdEncoding.DecodeString(runMetaEncryptedVector)
	if err != nil {
		t.Fatalf("样本本身解不开：%v", err)
	}
	got, reason, bad := openRunMeta(contract.RunMeta(sealed))
	if bad {
		t.Fatalf("开不开：%s", reason.Kind)
	}
	if !got.Encrypted {
		t.Fatal("加密开关没跟着过来：报告站会把密文文件路径也遮掉")
	}
	if len(got.Argv) == 0 || got.Argv[0] != "sshfleet2" {
		t.Fatalf("同一份样本的其余内容也该照旧：%+v", got)
	}
}

func TestOpenRunMetaRejectsShort(t *testing.T) {
	_, reason, bad := openRunMeta(contract.RunMeta{1, 2, 3})
	if !bad {
		t.Fatal("长度不够的那一段应当报错，不能当成空内容糊过去")
	}
	if reason.Kind != contract.CannotStartRunMetaLength {
		t.Fatalf("长度不够该走 runmeta_length，实际是 %s", reason.Kind)
	}
}

func TestOpenRunMetaRejectsWrongVersion(t *testing.T) {
	sealed, _ := base64.StdEncoding.DecodeString(runMetaVector)
	sealed[0] = 0x7f
	_, reason, bad := openRunMeta(contract.RunMeta(sealed))
	if !bad {
		t.Fatal("认不出的版本号应当报错")
	}
	if reason.Kind != contract.CannotStartRunMetaVersion {
		t.Fatalf("版本认不出该走 runmeta_version，实际是 %s", reason.Kind)
	}
}

func TestOpenRunMetaRejectsTampered(t *testing.T) {
	sealed, _ := base64.StdEncoding.DecodeString(runMetaVector)
	sealed[len(sealed)-1] ^= 0xff
	_, reason, bad := openRunMeta(contract.RunMeta(sealed))
	if !bad {
		t.Fatal("改过一个字节的那一段应当报错——改密钥漂了也走这条")
	}
	if reason.Kind != contract.CannotStartRunMetaOpen {
		t.Fatalf("解不开该走 runmeta_open，实际是 %s", reason.Kind)
	}
}
