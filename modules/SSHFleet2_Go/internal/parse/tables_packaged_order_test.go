package parse

// 随包判据表的顺序：认领 `client_failed` 的那一类必须排在「权限不足」之前（自定义区）。
//
// 判据是「报文里会带着远端原话」：提权失败时 sudo 自己的 `Permission denied` 跟在
// `sshfleet.transfer.client_failed:` 后面，而关键词是子串匹配、块内先命中者胜出——
// 「权限不足」写在前面，这一整条就被它认走，分类名与报文说的不是一件事。

import (
	"path/filepath"
	"slices"
	"testing"
)

func TestPackagedCategoryOrderPutsClientFailedFirst(t *testing.T) {
	// 判据表路径是随包写死的相对路径，没有注入点：切到模块根，让它按 ./config 找到。
	t.Chdir(filepath.Join("..", ".."))

	cats, _, _, _, fail := loadErrorKeywords()
	if fail != nil {
		t.Fatalf("随包判据表读不起来：%+v", *fail)
	}

	// 谁先认领：第一个关键词里含这一条的类，就是这条原文会落到的类。
	rank := func(keyword string) int {
		for i, c := range cats {
			if slices.Contains(c.Keywords, keyword) {
				return i
			}
		}
		return -1
	}

	clientFailed := rank("sshfleet.transfer.client_failed")
	denied := rank("permission denied")
	if clientFailed < 0 || denied < 0 {
		t.Fatalf("随包判据表里少了关键词：client_failed=%d，permission denied=%d", clientFailed, denied)
	}
	if clientFailed > denied {
		t.Fatalf("认领 client_failed 的那一类排在第 %d 位，晚于「权限不足」的第 %d 位——"+
			"带 Permission denied 的提权失败会被「权限不足」认走", clientFailed, denied)
	}
}

// 随包判据表的分空间顺序：根目录已满、目标磁盘已满要压在「上传失败已回滚」前面；
// 两条「未清干净」仍在最前，免得残留被别的分类抢走。
func TestPackagedCategoryOrderPutsSpaceShortBeforeRolledBack(t *testing.T) {
	t.Chdir(filepath.Join("..", ".."))

	cats, _, _, _, fail := loadErrorKeywords()
	if fail != nil {
		t.Fatalf("随包判据表读不起来：%+v", *fail)
	}

	rank := func(keyword string) int {
		for i, c := range cats {
			if slices.Contains(c.Keywords, keyword) {
				return i
			}
		}
		return -1
	}
	nameOf := func(keyword string) string {
		for _, c := range cats {
			if slices.Contains(c.Keywords, keyword) {
				return c.Name
			}
		}
		return ""
	}

	unclean := rank("sshfleet.transfer.rollback_partial")
	rootShort := rank("sshfleet.transfer.root_space_short")
	targetShort := rank("sshfleet.transfer.target_space_short")
	rolledBack := rank("sshfleet.transfer.rolled_back")
	for name, idx := range map[string]int{
		"rollback_partial": unclean, "root_space_short": rootShort,
		"target_space_short": targetShort, "rolled_back": rolledBack,
	} {
		if idx < 0 {
			t.Fatalf("随包判据表里少了关键词：%s", name)
		}
	}
	if unclean > rootShort || unclean > targetShort {
		t.Fatalf("未清干净应排在最前：rollback_partial=%d root=%d target=%d", unclean, rootShort, targetShort)
	}
	if rootShort > rolledBack || targetShort > rolledBack {
		t.Fatalf("测出来的空间不足应压过「上传失败已回滚」：root=%d target=%d rolled_back=%d",
			rootShort, targetShort, rolledBack)
	}
	if got := nameOf("sshfleet.transfer.root_space_short"); got != "根目录已满" {
		t.Fatalf("root_space_short 应归「根目录已满」，实际 %q", got)
	}
	if got := nameOf("sshfleet.transfer.target_space_short"); got != "目标磁盘已满" {
		t.Fatalf("target_space_short 应归「目标磁盘已满」，实际 %q", got)
	}
	if got := nameOf("sshfleet.transfer.client_failed"); got != "SFTP 通道未建立" {
		t.Fatalf("client_failed 应归「SFTP 通道未建立」，实际 %q", got)
	}
}
