package report

import (
	"encoding/base64"
	"reflect"
	"testing"

	"sshfleet/internal/contract"
)

// 这一串由 internal/parse 封出来（那边的 runmeta_test.go 拿同一串比「封出来是不是它」）。
// 这一侧比的是「这串能不能开回同一份内容」——两处密钥或格式一漂，必有一侧红。
const runMetaVector = "Ae0qGv11C7LfEUuKdmYle1LzvDOiRDSfWFz1LMoEUxyMt6PNuU1xiNtps6GsmDPdi0Snks/4a3nsB8j6AiQa1WAQbZORzUo8rEb7/LQTCX+1vW7CHRiJ+fvBa/6jwVcV6gLvf7EkIc9Zqut1CNWmpybDJaTWWrspwAPreXggx3+0eBmaXcJlpNgRB9hlQiGtlvIMrrlJ/gwO7A31UQTf0he4/iQkSCLhY9yMt2c2ejA43hPjcXXAbfZizMif0IKUBV58u1pdL/MMosuj+FLlTAXp+BqZvcjVVCNV3TYsrSZhbGzRPpuRb7cvMZ+8DmJKq/YyZGcQX/8LFYXLkY2TqjrIC8pfhYSBKNBxbSEFcPGtQMYDPH7YszknVDnpEw=="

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
		Argv:              []string{"sshfleet", "-f", "nodes.csv", "-c", "uptime"},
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
const runMetaEncryptedVector = "AcTZxjuQrq4mQqBSy77xaMcwWb9WuiO86WQUZDNyicLg+UKsBPsVajUeB39I2J5gHQVJbFYXDNVWZizWwqjg4FIQ/mXW0A89MfHw87qe2dFxhu5qANeHiYxIXNlRCbc8mvu+vjSo209MlTbiw8RMInzRcbElkmIrUFOIgsEUfBTuzQg4+slhH/7sN0kn2mKlIf33nMpCKIbHlj8TTL6WrmdNnS9Oxdfc1zfGcnK6nuFM86am5s+iNC/0rLZAL/8R8ho5ju3KlXVk1UpMdFHICjAypStzXkyrURRdWHnkqVphR4G/fGIdy3BpMFMqfKLTpI6TMJb6oXtQeQhex3hcHyVn5ovOtnVR3elaqANM5hGO8YQ63phWUT12CLtdLXGTktOQuBygKjV5poyphQC/"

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
	if len(got.Argv) == 0 || got.Argv[0] != "sshfleet" {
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
