/**
 * okf-guard — 檔案寫入自動防護（OpenCode V2 server plugin；形狀依 rtk.ts 範本）
 *
 * 目的（.okf/lessons-process.md §1/§7 之機械化根治）：
 *   本 repo 歷史發生過三次「編輯管線產生 U+FFFD 損毀」與一次「WORKLOG append
 *   吞掉歷史條目標題」。本 plugin 把偵測從「人工事後檢查（燒 token）」變成
 *   「寫入後即時機械攔截」：
 *
 *   1. execute.before：記下 edit/write 目標路徑；若目標為 docs/WORKLOG.md，
 *      先快照其「## 」條目數。
 *   2. execute.after：工具成功後 byte 級掃描目標——
 *      a) U+FFFD（損毀替換字元）或 PUA U+E000..U+F8FF → 編碼事故；
 *      b) WORKLOG 條目數少於快照 → append 吞掉歷史條目（違反「只增不刪」）。
 *      命中 → 把修復指令寫進工具結果（輸出內容 + metadata），模型下一步
 *      立即看到，無需人工發現。
 *
 *   設計約束：guard 不得讓工具執行失敗（全 try/catch）；只掃 <= 2 MB 小檔；
 *   逐字 codePointAt 掃描（不信 IndexOf／console 渲染——lessons §7）。
 */
import * as nodefs from "node:fs"
import * as nodepath from "node:path"
import { Plugin } from "@opencode/plugin"

const WATCH_EXT = /\.(md|txt|py|mjs|json|jsonc|yml|yaml|mk|toml|c|h|ts|js)$/i
const MAX_SCAN_BYTES = 2 * 1024 * 1024
const REPO_TOP_FILES = ["agents.md", "worklog.md"]

function norm(p: string): string {
  return p.replace(/\\/g, "/")
}

function isWatched(path: string): boolean {
  const n = norm(path)
  if (!WATCH_EXT.test(n)) return false
  const base = (n.split("/").pop() ?? "").toLowerCase()
  if (REPO_TOP_FILES.includes(base)) return true
  return /\/(docs|\.okf|data|sim|deploy|training|bindings)\//.test(n)
}

interface BadHit { pos: number; cp: number; ctx: string }

function scanBadChars(absPath: string): BadHit | null {
  try {
    const st = nodefs.statSync(absPath)
    if (!st.isFile() || st.size > MAX_SCAN_BYTES) return null
    const text = nodefs.readFileSync(absPath).toString("utf8")
    for (let i = 0; i < text.length; i++) {
      const cp = text.codePointAt(i)
      if (cp === undefined) continue
      if (cp === 0xfffd || (cp >= 0xe000 && cp <= 0xf8ff)) {
        return { pos: i, cp, ctx: text.slice(Math.max(0, i - 24), i + 24).replace(/\n/g, "\\n") }
      }
    }
  } catch { /* 掃描失敗靜默（guard 不得讓工具失敗） */ }
  return null
}

function countWorklogEntries(rootDir: string, editPath: string): number {
  try {
    const wl = nodepath.join(rootDir, "docs", "WORKLOG.md")
    if (norm(editPath).toLowerCase() !== norm(wl).toLowerCase()) return -1
    const text = nodefs.readFileSync(wl).toString("utf8")
    const m = text.match(/^## /gm)
    return m ? m.length : 0
  } catch {
    return -1
  }
}

export default Plugin.define({
  id: "okf-guard",
  setup(ctx) {
    const root = ctx.location?.directory ?? process.cwd()
    let lastEditPath: string | null = null
    let worklogCountBefore = -1

    void ctx.tool.hook("execute.before", (event) => {
      try {
        const e = event as unknown as { tool?: string; input?: { path?: string } }
        if (e?.tool !== "edit" && e?.tool !== "write") return
        const p = (e?.input?.path as string | undefined) ?? null
        lastEditPath = p
        if (p && /worklog\.md$/i.test(norm(p))) {
          worklogCountBefore = countWorklogEntries(root, p)
        } else {
          worklogCountBefore = -1
        }
      } catch { /* guard 不得干擾工具 */ }
    })

    void ctx.tool.hook("execute.after", (event) => {
      try {
        const e = event as unknown as {
          status?: string
          input?: { path?: string }
          result?: Record<string, unknown>
        }
        if (e?.status !== "completed") return
        const p = ((e?.input?.path as string | undefined) ?? lastEditPath) as string | null
        if (!p || !isWatched(p)) return

        const problems: string[] = []
        const bad = scanBadChars(p)
        if (bad) {
          problems.push(
            `偵測到損毀字元 U+${bad.cp.toString(16).toUpperCase()} @ pos ${bad.pos}` +
            `（上下文 "${bad.ctx}"）＝編輯管線編碼事故。修復：逐字掃描定位、` +
            `Substring 切除重組、UTF8-no-BOM 寫回；不得重寫整檔、不得把該字元` +
            `字面寫進任何 repo 檔案（描述事故用文字）`,
          )
        }
        if (p && /worklog\.md$/i.test(norm(p)) && worklogCountBefore >= 0) {
          const now = countWorklogEntries(root, p)
          if (now >= 0 && now < worklogCountBefore) {
            problems.push(
              `WORKLOG 條目數倒退（${worklogCountBefore} → ${now}）：本次編輯吞掉了` +
              `既有條目的「## 」標題行（違反「只新增不刪除」）。立刻把被吞標題原樣` +
              `補回（插入點邊界行必須在 oldString 與 newString 同時出現），再重跑` +
              ` python data/scripts/check_worklog.py 確認`,
            )
          }
        }
        if (!problems.length) return
        const msg = `[OKF-GUARD] FAIL — ${problems.join(" | ")} （okf-guard plugin 自動攔截；處理完才可宣稱任務完成）`
        const r = (e.result ?? {}) as Record<string, unknown>
        const next: Record<string, unknown> = {
          ...r,
          metadata: { ...(r.metadata as object | undefined), okfGuard: msg },
        }
        for (const key of ["title", "output", "content"]) {
          const v = r[key]
          if (typeof v === "string") next[key] = `${v}\n${msg}`
        }
        e.result = next
        try { console.error(msg) } catch { /* noop */ }
      } catch { /* guard 不得讓工具失敗 */ }
    })
  },
})
