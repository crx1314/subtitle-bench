#!/usr/bin/env python3
"""Browser-level regression tests for Subtitle Bench.

Optional local/CI check (not required to use the app):
    pip install playwright && playwright install chromium
    python3 tests/e2e.py

The suite drives a real Chromium page against index.html via file://, verifies
the full editing loop, downloads exported SRT files, checks encoding support,
and confirms the page makes no network requests.
"""
from __future__ import annotations

import codecs
import os
import sys
import tempfile
import time
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError as exc:  # pragma: no cover
    print("需要先安装 Playwright：pip install playwright && playwright install chromium")
    raise SystemExit(2) from exc

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
CHROMIUM_CANDIDATES = [
    "/usr/local/bin/chromium",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
]


def find_chromium() -> str | None:
    # In CI, always use the Playwright-bundled Chromium installed by `playwright install`.
    if os.environ.get("PLAYWRIGHT_USE_BUNDLED") == "1":
        return None
    for candidate in CHROMIUM_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None  # let Playwright use its bundled browser


def make_page(browser, width=1440, height=900):
    context = browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True)
    page = context.new_page()
    errors: list[str] = []
    requests: list[str] = []
    page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
    page.on("console", lambda msg: errors.append(f"console.error: {msg.text}") if msg.type == "error" else None)
    page.on("request", lambda request: requests.append(request.url))
    page.goto(INDEX.as_uri())
    page.wait_for_timeout(200)
    return context, page, errors, requests


def assert_no_js_errors(errors: list[str], label: str) -> None:
    assert not errors, f"{label}: JavaScript 报错 -> {errors}"


def wait_until(predicate, timeout_ms: int = 6000, message: str = "") -> None:
    """CSP blocks eval-based wait_for_function, so poll from Python instead."""
    deadline = time.time() + timeout_ms / 1000
    last_error = None
    while time.time() < deadline:
        try:
            if predicate():
                return
        except Exception as error:  # page may be mid-render
            last_error = error
        time.sleep(0.05)
    raise AssertionError(message or f"等待条件超时（{timeout_ms}ms），最后一次错误：{last_error}")


def load_demo(page) -> None:
    page.click("#btnLoadDemo")
    page.wait_for_selector("#workspaceView:not([hidden])")
    page.wait_for_timeout(250)


def row_texts(page) -> list[str]:
    return page.locator("#cueTableBody .cue-row").all_inner_texts()


def first_row_time(page, css: str) -> str:
    return page.locator("#cueTableBody .cue-row").first.locator(css).first.inner_text().strip()


def cell_time(page, row_index: int, column: int) -> str:
    return page.locator("#cueTableBody .cue-row").nth(row_index).locator("td").nth(column).inner_text().strip()


def last_toast(page) -> str:
    return page.locator("#toastHost .toast").last.inner_text()


def check_initial_and_demo(browser) -> None:
    context, page, errors, requests = make_page(browser)
    assert page.locator("#emptyView").is_visible()
    assert not page.locator("#workspaceView").is_visible()
    assert page.locator("#btnExportTop").is_disabled()
    assert page.locator("#btnUndo").is_disabled()
    assert "支持单份 SRT 精修" in page.locator(".hero-lead").inner_text()
    assert "不保留样式" in page.locator(".hero-lead").inner_text()
    assert "不支持 VTT" in page.locator(".hero-lead").inner_text()
    assert "支持 SRT 文件 / 拖拽 / 粘贴" in page.locator(".hero-note").inner_text()
    assert "ASS / SSA 可在页面内先转 SRT" in page.locator(".hero-note").inner_text()
    page.screenshot(path=str(Path(tempfile.gettempdir()) / "subtitle-bench-empty.png"))

    # Shortcut help entry: button, '?' key, and Escape.
    page.click("#btnShortcuts")
    assert page.locator("#shortcutsModal").is_visible()
    assert page.locator("#shortcutsModal .shortcut-item").count() >= 9
    assert "不读取视频" in page.locator("#shortcutsModal").inner_text()
    assert "单次精修一份字幕" in page.locator("#shortcutsModal").inner_text()
    page.keyboard.press("Escape")
    assert not page.locator("#shortcutsModal").is_visible()
    page.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true, cancelable: true }))")
    page.wait_for_timeout(80)
    assert page.locator("#shortcutsModal").is_visible(), "? 键应能打开快捷键帮助"
    page.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true, cancelable: true }))")
    page.wait_for_timeout(80)
    assert not page.locator("#shortcutsModal").is_visible(), "再按 ? 应关闭快捷键帮助"

    load_demo(page)
    assert page.locator("#metricCount").inner_text() == "14"
    assert page.locator("#metricIssues").inner_text() == "6"
    assert page.locator("#qcPill").inner_text() == "6 处异常"
    assert page.locator("#cueTableBody .cue-row").count() == 14
    assert page.locator("#fixOverlapCount").inner_text() == "2"
    assert page.locator("#fixShortCount").inner_text() == "1"
    assert page.locator("#fileMeta").inner_text() == "演示样本"
    assert page.locator("#btnExportTop").is_enabled()
    assert page.locator("#encodingSelect").is_disabled(), "演示样本没有原始字节，编码重读应禁用"
    assert page.locator("#btnReapplyEncoding").is_disabled()
    assert page.locator("#editStart").input_value() == "00:00:04,000"
    assert page.locator("#editEnd").input_value() == "00:00:06,200"
    assert page.locator("#inspIssueBadge").inner_text() == "无异常"
    assert "00:00:04,000" in page.locator("#inspOrigin").inner_text()
    assert "00:00:04,000" in page.locator("#inspCurrent").inner_text()
    assert page.locator("#inspDelta").inner_text() == "尚未修改"
    assert not page.locator("#tableEmpty").is_visible()

    # Clicking the “待处理 6 处” metric filters directly to issue cues.
    assert page.locator("#metricIssuesBtn").is_enabled()
    page.click("#metricIssuesBtn")
    page.wait_for_timeout(80)
    assert page.locator("#filterSelect").input_value() == "issues"
    assert page.locator("#cueTableBody .cue-row").count() == 6
    assert "匹配 6 条 / 共 14 条" in page.locator("#visibleCount").inner_text()
    page.select_option("#filterSelect", "all")
    assert page.locator("#cueTableBody .cue-row").count() == 14

    # Timeline “只看异常” toggle redraws the canvas with fewer blocks.
    canvas_before = page.locator("#timelineCanvas").evaluate("c => c.toDataURL()")
    page.click("#btnTimelineIssues")
    assert page.locator("#btnTimelineIssues").get_attribute("aria-pressed") == "true"
    canvas_after = page.locator("#timelineCanvas").evaluate("c => c.toDataURL()")
    assert canvas_before != canvas_after, "只看异常后时间轴应重绘"
    page.click("#btnTimelineIssues")
    assert page.locator("#btnTimelineIssues").get_attribute("aria-pressed") == "false"

    # Selecting the overlapping cue reveals its diagnostics and quick actions.
    page.locator('#cueTableBody .cue-row[data-id="c3"]').click()
    assert page.locator("#inspCueNo").inner_text() == "003"
    assert "1 项异常" in page.locator("#inspIssueBadge").inner_text()
    assert "重叠" in page.locator("#inspIssues").inner_text()
    assert "与上一条重叠 0.40 秒" in page.locator("#inspIssues").inner_text()
    assert page.locator('#inspIssues [data-issue-action="shift"]').is_visible()
    assert page.locator('#inspIssues [data-issue-action="prev"]').is_visible()
    page.click('#inspIssues [data-issue-action="prev"]')
    page.wait_for_timeout(80)
    assert page.locator("#inspCueNo").inner_text() == "002"
    page.locator('#cueTableBody .cue-row[data-id="c3"]').click()
    page.click('#inspIssues [data-issue-action="shift"]')
    page.wait_for_timeout(120)
    assert cell_time(page, 2, 2) == "00:00:09,040"
    assert cell_time(page, 2, 3) == "00:00:11,640"
    page.click("#btnUndo")
    page.wait_for_timeout(80)
    assert cell_time(page, 2, 2) == "00:00:08,600"
    assert page.locator("#qcPill").inner_text() == "6 处异常"

    # Selecting the empty cue shows both empty-text and warning state.
    page.locator('#cueTableBody .cue-row[data-id="c9"]').click()
    assert page.locator("#editText").input_value() == ""
    assert "字幕文本为空" in page.locator("#inspIssues").inner_text()

    # Clicking a block on the canvas selects the corresponding cue.
    box = page.locator("#timelineCanvas").bounding_box()
    assert box is not None
    plot_width = box["width"] - 44 - 12
    cue2_x = box["x"] + 44 + ((6500 + 9000) / 2 / 47000) * plot_width
    cue2_y = box["y"] + 28 + 34 + 14  # lane B, middle of the second track
    page.mouse.click(cue2_x, cue2_y)
    page.wait_for_timeout(120)
    assert page.locator("#inspCueNo").inner_text() == "002"
    assert "很多字幕的问题" in page.locator("#editText").input_value()

    page.screenshot(path=str(Path(tempfile.gettempdir()) / "subtitle-bench-demo.png"))
    assert_no_js_errors(errors, "demo")
    assert all(url.startswith("file://") or url.startswith("blob:") for url in requests), f"发现外部请求: {requests}"
    context.close()


def check_offset_undo_redo(browser) -> None:
    context, page, errors, _ = make_page(browser)
    load_demo(page)

    page.fill("#offsetInput", "1.5")
    assert "延后 1.500 秒" in page.locator("#offsetPreview").inner_text()
    page.click("#btnApplyOffset")
    page.wait_for_timeout(150)
    assert first_row_time(page, ".col-time") == "00:00:05,500"
    assert cell_time(page, 0, 2) == "00:00:05,500"
    assert cell_time(page, 0, 3) == "00:00:07,700"
    assert page.locator("#btnUndo").is_enabled()
    assert "整体平移" in page.locator("#btnUndo").get_attribute("title")
    assert "已整体延后 1.500 秒" in page.locator("#toastHost").inner_text()

    # Preset chips update the input and highlight state.
    page.click('.preset-chip[data-offset="-0.5"]')
    assert page.locator("#offsetInput").input_value() == "-0.5"
    assert "提前 0.500 秒" in page.locator("#offsetPreview").inner_text()
    assert "is-active" in page.locator('.preset-chip[data-offset="-0.5"]').get_attribute("class")

    # Undo / redo through the header buttons.
    page.click("#btnUndo")
    assert cell_time(page, 0, 2) == "00:00:04,000"
    assert page.locator("#btnRedo").is_enabled()
    page.click("#btnRedo")
    assert cell_time(page, 0, 2) == "00:00:05,500"
    assert page.locator("#btnRedo").is_disabled()

    # Keyboard undo / redo (focus is not in a form field).
    page.locator("#btnApplyOffset").focus()
    page.keyboard.press("Control+z")
    page.wait_for_timeout(80)
    assert cell_time(page, 0, 2) == "00:00:04,000"
    page.keyboard.press("Control+Shift+z")
    page.wait_for_timeout(80)
    assert cell_time(page, 0, 2) == "00:00:05,500"

    # Enter in the offset field applies the operation too.
    page.fill("#offsetInput", "0.25")
    page.press("#offsetInput", "Enter")
    page.wait_for_timeout(100)
    assert cell_time(page, 0, 2) == "00:00:05,750"
    page.click("#btnUndo")
    page.click("#btnUndo")
    assert cell_time(page, 0, 2) == "00:00:04,000"
    assert page.locator("#btnUndo").is_disabled()

    # A large negative shift clamps at zero and warns the user.
    page.fill("#offsetInput", "-10")
    assert "贴齐零点" in page.locator("#offsetPreview").inner_text()
    page.click("#btnApplyOffset")
    page.wait_for_timeout(100)
    assert cell_time(page, 0, 2) == "00:00:00,000"
    assert "被贴齐到 00:00:00,000" in page.locator("#toastHost").inner_text()
    assert page.locator("#inspectorBody").is_visible()

    # Zero is rejected without creating history.
    page.click("#btnUndo")
    undo_title = page.locator("#btnUndo").get_attribute("title")
    page.fill("#offsetInput", "0")
    page.click("#btnApplyOffset")
    assert "偏移量为 0" in page.locator("#toastHost").inner_text()
    assert page.locator("#btnUndo").get_attribute("title") == undo_title

    assert_no_js_errors(errors, "offset")
    context.close()


def check_auto_fixes(browser) -> None:
    context, page, errors, _ = make_page(browser)
    load_demo(page)

    page.click("#btnFixOverlap")
    page.wait_for_timeout(120)
    assert cell_time(page, 2, 2) == "00:00:09,040"
    assert cell_time(page, 2, 3) == "00:00:11,640"
    assert cell_time(page, 3, 2) == "00:00:11,680"
    assert cell_time(page, 3, 3) == "00:00:12,030"
    # The inverted cue is pushed forward but keeps a zero duration.
    assert cell_time(page, 7, 2) == "00:00:26,980"
    assert cell_time(page, 7, 3) == "00:00:26,980"
    assert page.locator("#qcPill").inner_text() == "4 处异常"
    assert page.locator("#fixOverlapCount").inner_text() == "0"
    assert page.locator("#btnFixOverlap").is_disabled()
    assert "0 处" not in page.locator("#qcPill").inner_text()

    # Undo restores everything from the snapshot.
    page.click("#btnUndo")
    assert cell_time(page, 2, 2) == "00:00:08,600"
    assert page.locator("#qcPill").inner_text() == "6 处异常"

    page.click("#btnFixShort")
    page.wait_for_timeout(120)
    assert cell_time(page, 3, 2) == "00:00:11,600"
    assert cell_time(page, 3, 3) == "00:00:12,300"
    assert cell_time(page, 3, 4) == "0.700 s"
    assert page.locator("#fixShortCount").inner_text() == "0"
    assert page.locator("#btnFixShort").is_disabled()
    assert page.locator("#qcPill").inner_text() == "5 处异常"

    # Repairs can be chained: after overlap fix no new overlaps are introduced.
    page.click("#btnFixOverlap")
    page.wait_for_timeout(120)
    assert page.locator("#fixOverlapCount").inner_text() == "0"
    assert page.locator("#fixShortCount").inner_text() == "0"

    # Two undos return to the original state.
    page.click("#btnUndo")
    page.click("#btnUndo")
    assert page.locator("#qcPill").inner_text() == "6 处异常"

    assert_no_js_errors(errors, "fixes")
    context.close()


def check_remap_and_fps(browser) -> None:
    context, page, errors, _ = make_page(browser)
    load_demo(page)

    # FPS conversion: 23.976 -> 25.
    page.click('.ops-tab[data-tab="fps"]')
    assert page.locator("#tab-fps").is_visible()
    assert "时间 × 0.95904" in page.locator("#fpsPreview").inner_text()
    page.fill("#fpsSource", "25")
    page.fill("#fpsTarget", "23.976")
    assert "时间 × 1.04271" in page.locator("#fpsPreview").inner_text()
    page.click(".fps-chip[data-source='23.976']")
    assert page.locator("#fpsSource").input_value() == "23.976"
    assert page.locator("#fpsTarget").input_value() == "25"
    page.click("#btnApplyFps")
    page.wait_for_timeout(120)
    assert cell_time(page, 0, 2) == "00:00:03,836"
    assert cell_time(page, 0, 3) == "00:00:05,946"
    page.click("#btnUndo")

    # Invalid fps values are rejected and do not create history.
    page.fill("#fpsSource", "0")
    assert "大于 0" in page.locator("#fpsPreview").inner_text()
    undo_title = page.locator("#btnUndo").get_attribute("title")
    page.click("#btnApplyFps")
    assert page.locator("#btnUndo").get_attribute("title") == undo_title

    # Two-anchor remap.
    page.click('.ops-tab[data-tab="remap"]')
    assert page.locator("#remapOldStart").input_value() == "00:00:04,000"
    assert page.locator("#remapOldEnd").input_value() == "00:00:44,800"
    assert page.locator("#remapNewStart").input_value() == "00:00:04,000"
    page.fill("#remapOldStart", "00:00:04,000")
    page.fill("#remapOldEnd", "00:00:44,800")
    page.fill("#remapNewStart", "00:00:05,000")
    page.fill("#remapNewEnd", "00:00:42,800")
    assert "时间 × 0.92647" in page.locator("#remapPreview").inner_text()
    assert page.locator("#remapDiff").is_visible()
    diff_text = page.locator("#remapDiff").inner_text()
    assert "00:00:04,000 → 00:00:05,000" in diff_text
    assert "00:00:44,800 → 00:00:42,800" in diff_text
    assert "共 14 条" in diff_text and "贴零 0 条" in diff_text
    title_before_remap = page.locator("#btnUndo").get_attribute("title")

    # First click only previews and asks for confirmation; nothing changes yet.
    page.click("#btnApplyRemap")
    page.wait_for_timeout(100)
    assert cell_time(page, 0, 2) == "00:00:04,000"
    assert page.locator("#btnUndo").get_attribute("title") == title_before_remap
    assert "确认应用重排" in page.locator("#btnApplyRemapLabel").inner_text()
    assert page.locator("#remapConfirmHint").is_visible()

    # Changing an anchor resets the pending confirmation.
    page.fill("#remapNewStart", "00:00:05,100")
    assert page.locator("#btnApplyRemapLabel").inner_text() == "应用两点对齐"
    assert not page.locator("#remapConfirmHint").is_visible()
    page.fill("#remapNewStart", "00:00:05,000")
    page.click("#btnApplyRemap")
    page.click("#btnApplyRemap")
    page.wait_for_timeout(120)
    assert cell_time(page, 0, 2) == "00:00:05,000"
    assert cell_time(page, 0, 3) == "00:00:07,038"
    assert page.locator("#inspIssueBadge").inner_text() == "无异常"
    assert "已按两个锚点重排" in page.locator("#toastHost").inner_text()

    # Anchor validation: end before start is blocked.
    page.fill("#remapOldEnd", "00:00:03,000")
    assert "源终点必须晚于源起点" in page.locator("#remapPreview").inner_text()
    title_before = page.locator("#btnUndo").get_attribute("title")
    page.click("#btnApplyRemap")
    assert page.locator("#btnUndo").get_attribute("title") == title_before

    # “Fill current range” reflects the already-remapped cue timings.
    page.click("#btnFillRange")
    assert page.locator("#remapOldStart").input_value() == "00:00:05,000"
    assert "已把当前时间范围填入" in page.locator("#toastHost").inner_text()

    # Schema shows valid hint after fixing anchors.
    page.fill("#remapOldEnd", "00:00:44,800")
    page.fill("#remapNewStart", "00:00:05,000")
    page.fill("#remapNewEnd", "00:00:42,800")
    assert "is-good" in page.locator("#remapPreview").get_attribute("class")

    page.click("#btnUndo")
    assert cell_time(page, 0, 2) == "00:00:04,000"

    assert_no_js_errors(errors, "remap/fps")
    context.close()


def check_inspector(browser) -> None:
    context, page, errors, _ = make_page(browser)
    load_demo(page)

    # Manual edit resolves the short cue.
    page.locator('#cueTableBody .cue-row[data-id="c4"]').click()
    assert "时长过短 0.35 秒" in page.locator("#inspIssues").inner_text()
    assert page.locator('#inspIssues [data-issue-action="extend"]').is_visible()
    page.click('#inspIssues [data-issue-action="extend"]')
    page.wait_for_timeout(100)
    assert cell_time(page, 3, 3) == "00:00:12,300"
    assert page.locator("#inspDelta").inner_text().startswith("原 → 现：")
    assert "结束 +0.350s" in page.locator("#inspDelta").inner_text()
    page.click("#btnUndo")
    page.wait_for_timeout(80)
    assert cell_time(page, 3, 3) == "00:00:11,950"
    assert page.locator("#inspDelta").inner_text() == "尚未修改"

    page.fill("#editStart", "00:00:11,500")
    page.fill("#editEnd", "00:00:12,200")
    assert page.locator("#editDuration").inner_text() == "0.700 s"
    page.fill("#editText", "手动精修后的字幕\n第二行保留")
    page.click("#btnApplyCue")
    page.wait_for_timeout(120)
    assert page.locator("#fixShortCount").inner_text() == "0"
    assert page.locator("#qcPill").inner_text() == "5 处异常"
    assert "手动精修后的字幕 / 第二行保留" in row_texts(page)[3]
    assert page.locator("#inspIssueBadge").inner_text() == "无异常"
    assert page.locator("#inspOrigin").inner_text() == "00:00:11,600 → 00:00:11,950"
    assert page.locator("#inspCurrent").inner_text() == "00:00:11,500 → 00:00:12,200"
    delta = page.locator("#inspDelta").inner_text()
    assert "原 → 现：" in delta and "开始 −0.100s" in delta and "结束 +0.250s" in delta and "文本已修改" in delta

    # Editing the origin text then applying is recorded as one undo step.
    page.click("#btnUndo")
    assert "太短" in row_texts(page)[3]
    assert page.locator("#fixShortCount").inner_text() == "1"

    # Invalid time codes and reversed durations are blocked with errors.
    page.locator('#cueTableBody .cue-row[data-id="c4"]').click()
    title_before = page.locator("#btnUndo").get_attribute("title")
    page.fill("#editEnd", "00:00:11,000")
    assert "is-bad" in page.locator("#editDuration").get_attribute("class")
    page.click("#btnApplyCue")
    assert "结束时间必须晚于开始时间" in page.locator("#toastHost").inner_text()
    assert page.locator("#btnUndo").get_attribute("title") == title_before
    page.fill("#editEnd", "not-a-time")
    assert page.locator("#editDuration").inner_text() == "格式有误"
    page.click("#btnApplyCue")
    assert "结束时间格式有误" in page.locator("#toastHost").inner_text()
    assert page.locator("#btnUndo").get_attribute("title") == title_before
    page.fill("#editEnd", "00:00:11,950")

    # Nudge buttons shift the cue and preserve unrelated state.
    page.click("#btnNudgeForward")
    page.wait_for_timeout(100)
    assert page.locator("#editStart").input_value() == "00:00:11,700"
    assert page.locator("#editEnd").input_value() == "00:00:12,050"
    assert "微调第 4 条" in page.locator("#btnUndo").get_attribute("title")
    page.click("#btnNudgeBack")
    page.wait_for_timeout(100)
    assert page.locator("#editStart").input_value() == "00:00:11,600"

    # Fill the empty cue.
    page.locator('#cueTableBody .cue-row[data-id="c9"]').click()
    assert page.locator("#editText").input_value() == ""
    page.fill("#editText", "这条空字幕被补上了")
    page.click("#btnApplyCue")
    page.wait_for_timeout(100)
    assert page.locator("#qcPill").inner_text() == "5 处异常"
    assert "这条空字幕被补上了" in row_texts(page)[8]

    # Arrow keys navigate the filtered list; '/' focuses search.
    page.locator("#cueTableBody .cue-row.is-selected").focus()
    page.keyboard.press("ArrowUp")
    page.wait_for_timeout(80)
    assert page.locator("#inspCueNo").inner_text() == "008"
    page.keyboard.press("Escape")
    page.locator("#inspectorBody").click(position={"x": 10, "y": 10})
    page.keyboard.press("/")
    assert page.evaluate("document.activeElement && document.activeElement.id") == "searchInput"
    page.keyboard.type("重叠")
    page.keyboard.press("Escape")
    assert page.locator("#searchInput").input_value() == ""
    assert page.locator("#cueTableBody .cue-row").count() == 14

    assert_no_js_errors(errors, "inspector")
    context.close()


def check_search_filter_pagination(browser, tmpdir: Path) -> None:
    context, page, errors, _ = make_page(browser)
    load_demo(page)

    page.fill("#searchInput", "重叠")
    page.wait_for_timeout(100)
    assert page.locator("#cueTableBody .cue-row").count() == 3, "标题、正文与修复说明中共有三处“重叠”"
    assert "匹配 3 条 / 共 14 条" in page.locator("#visibleCount").inner_text()
    assert page.locator("#searchInput").input_value() == "重叠"

    page.click("#btnClearSearch")
    assert page.locator("#cueTableBody .cue-row").count() == 14

    page.select_option("#filterSelect", "issues")
    assert page.locator("#cueTableBody .cue-row").count() == 6
    page.select_option("#filterSelect", "short")
    assert page.locator("#cueTableBody .cue-row").count() == 1
    assert "太短" in row_texts(page)[0]
    page.select_option("#filterSelect", "invalid")
    assert "结束时间比开始时间还早" in row_texts(page)[0]
    page.select_option("#filterSelect", "long")
    assert "长达 9.8 秒" in row_texts(page)[0]
    page.select_option("#filterSelect", "empty")
    assert "（空文本" in row_texts(page)[0]
    page.select_option("#filterSelect", "overlap")
    assert page.locator("#cueTableBody .cue-row").count() == 2

    page.fill("#searchInput", "完全不存在的内容")
    page.wait_for_timeout(120)
    assert page.locator("#tableEmpty").is_visible()
    assert page.locator("#cueTableBody .cue-row").count() == 0
    assert "无匹配结果" in page.locator("#pageInfo").inner_text()
    page.click("#btnResetFilter")
    assert page.locator("#cueTableBody .cue-row").count() == 14
    assert page.locator("#filterSelect").input_value() == "all"

    # 600 cues: verify pagination, search and navigation.
    lines = []
    for i in range(600):
        start = i * 1100
        end = start + 750
        fmt = lambda ms: f"{ms // 3600000:02d}:{(ms % 3600000) // 60000:02d}:{(ms % 60000) // 1000:02d},{ms % 1000:03d}"
        lines += [str(i + 1), f"{fmt(start)} --> {fmt(end)}", f"批量字幕第 {i + 1} 条"]
        lines.append("")
    big_file = tmpdir / "batch-600.srt"
    big_file.write_text("\r\n".join(lines), encoding="utf-8")
    page.set_input_files("#fileInput", str(big_file))
    wait_until(lambda: page.locator("#metricCount").inner_text() == "600", message="600 条大字幕未能载入")
    assert page.locator("#cueTableBody .cue-row").count() == 80
    assert page.locator("#pageNumber").inner_text() == "1 / 8"
    assert page.locator("#btnPrevPage").is_disabled()
    page.click("#btnNextPage")
    assert page.locator("#pageNumber").inner_text() == "2 / 8"
    assert "批量字幕第 81 条" in row_texts(page)[0]
    page.fill("#searchInput", "第 600 条")
    page.wait_for_timeout(100)
    assert page.locator("#cueTableBody .cue-row").count() == 1
    assert page.locator("#pageNumber").inner_text() == "1 / 1"
    assert "批量字幕第 600 条" in row_texts(page)[0]

    assert_no_js_errors(errors, "search/filter/pagination")
    context.close()


def check_import_export(browser, tmpdir: Path) -> None:
    context, page, errors, _ = make_page(browser)
    load_demo(page)

    # Export confirmation can be cancelled without downloading.
    page.click("#btnExportTop")
    assert page.locator("#exportModal").is_visible()
    page.click("#btnExportCancel")
    assert not page.locator("#exportModal").is_visible()

    # Default export: summary modal first, then CRLF UTF-8 without BOM, 14 cues.
    page.click("#btnExportTop")
    assert page.locator("#exportModal").is_visible()
    assert page.locator("#exportCount").inner_text() == "14 条"
    assert page.locator("#exportFixed").inner_text() == "0 条"
    assert page.locator("#exportOps").inner_text() == "未做校时或修复"
    assert page.locator("#exportEncoding").inner_text() == "UTF-8（无 BOM）"
    assert "仅导出 SRT" in page.locator("#exportModal").inner_text()
    assert "ASS / SSA 样式不保留" in page.locator("#exportModal").inner_text()
    with page.expect_download() as download_info:
        page.click("#btnExportConfirm")
    download = download_info.value
    assert download.suggested_filename == "demo_retimed.srt"
    assert not page.locator("#exportModal").is_visible()
    path = tmpdir / "demo_export.srt"
    download.save_as(str(path))
    raw = path.read_bytes()
    assert not raw.startswith(codecs.BOM_UTF8)
    text = raw.decode("utf-8")
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")
    assert text.startswith("1\r\n00:00:04,000 --> 00:00:06,200\r\n夜班的第一条规则")
    assert text.count(" --> ") == 14

    # BOM option is reflected in the confirmation summary.
    page.click('label[for="exportBom"]')
    assert page.locator("#exportBom").is_checked()
    page.click("#btnExportTop")
    assert page.locator("#exportEncoding").inner_text() == "UTF-8（带 BOM）"
    with page.expect_download() as download_info:
        page.click("#btnExportConfirm")
    path2 = tmpdir / "demo_export_bom.srt"
    download_info.value.save_as(str(path2))
    assert path2.read_bytes().startswith(codecs.BOM_UTF8)

    # Export after an edit reflects the current cues; Ctrl+S opens the same confirmation.
    page.fill("#offsetInput", "2")
    page.click("#btnApplyOffset")
    page.wait_for_timeout(100)
    page.locator("#btnApplyOffset").focus()
    page.keyboard.press("Control+s")
    page.wait_for_timeout(100)
    assert page.locator("#exportModal").is_visible()
    assert page.locator("#exportFixed").inner_text() == "14 条"
    assert "整体平移 +2.000 秒" in page.locator("#exportOps").inner_text()
    with page.expect_download() as download_info:
        page.click("#btnExportConfirm")
    path3 = tmpdir / "demo_export_offset.srt"
    download_info.value.save_as(str(path3))
    exported = path3.read_bytes().decode("utf-8-sig")
    assert exported.startswith("1\r\n00:00:06,000 --> 00:00:08,200")
    page.click('label[for="exportBom"]')  # back to no BOM

    # GB18030 file import (common with older Chinese subtitle groups).
    gb_text = "1\r\n00:00:01,500 --> 00:00:03,250\r\n这是 GB18030 编码的中文字幕\r\n\r\n2\r\n00:00:04,000 --> 00:00:05,200\r\n第二条"
    gb_file = tmpdir / "legacy-gbk.srt"
    gb_file.write_bytes(gb_text.encode("gb18030"))
    page.set_input_files("#fileInput", str(gb_file))
    wait_until(lambda: page.locator("#fileName").inner_text() == "legacy-gbk.srt", message="GB18030 文件未能载入")
    assert page.locator("#fileMeta").inner_text() == "GB18030"
    assert page.locator("#metricCount").inner_text() == "2"
    assert "这是 GB18030 编码的中文字幕" in row_texts(page)[0]
    assert page.locator("#btnUndo").is_disabled()
    assert page.locator("#encodingSelect").is_enabled()
    assert page.locator("#btnReapplyEncoding").is_enabled()

    # Manual encoding override: forcing UTF-8 on GB18030 fails clearly without losing the project.
    page.select_option("#encodingSelect", "utf-8")
    page.click("#btnReapplyEncoding")
    page.wait_for_timeout(150)
    assert "按 UTF-8 解码失败" in last_toast(page)
    assert page.locator("#fileName").inner_text() == "legacy-gbk.srt"
    assert page.locator("#fileMeta").inner_text() == "GB18030"
    page.select_option("#encodingSelect", "gb18030")
    page.click("#btnReapplyEncoding")
    wait_until(lambda: "已按 GB18030 重新读取" in page.locator("#toastHost").inner_text(), message="GB18030 重读未提示成功")
    assert page.locator("#fileMeta").inner_text() == "GB18030"
    assert "这是 GB18030 编码的中文字幕" in row_texts(page)[0]

    # UTF-16 LE BOM file import.
    utf16_file = tmpdir / "utf16.srt"
    utf16_file.write_bytes(codecs.BOM_UTF16_LE + "1\r\n00:00:02,000 --> 00:00:03,000\r\nUTF-16 字幕".encode("utf-16-le"))
    page.set_input_files("#fileInput", str(utf16_file))
    wait_until(lambda: page.locator("#fileName").inner_text() == "utf16.srt", message="UTF-16 文件未能载入")
    assert page.locator("#fileMeta").inner_text() == "UTF-16 LE"
    assert "UTF-16 字幕" in row_texts(page)[0]

    # Manual override on a valid UTF-8 file actually re-decodes, then switching back restores the text.
    manual_text = "1\r\n00:00:01,000 --> 00:00:02,000\r\n手动编码覆盖测试"
    manual_file = tmpdir / "manual-encoding.srt"
    manual_file.write_text(manual_text, encoding="utf-8")
    page.set_input_files("#fileInput", str(manual_file))
    wait_until(lambda: page.locator("#fileName").inner_text() == "manual-encoding.srt", message="UTF-8 文件未能载入")
    assert page.locator("#fileMeta").inner_text() == "UTF-8"
    assert "手动编码覆盖测试" in row_texts(page)[0]
    page.select_option("#encodingSelect", "gb18030")
    page.click("#btnReapplyEncoding")
    wait_until(lambda: page.locator("#fileMeta").inner_text() == "GB18030", message="手动切换 GB18030 未生效")
    assert "手动编码覆盖测试" not in row_texts(page)[0], "按 GB18030 重读 UTF-8 文件应暂时显示为乱码"
    page.select_option("#encodingSelect", "utf-8")
    page.click("#btnReapplyEncoding")
    wait_until(lambda: page.locator("#fileMeta").inner_text() == "UTF-8", message="切回 UTF-8 未生效")
    assert "手动编码覆盖测试" in row_texts(page)[0]

    # Bytes that defeat both UTF-8 and GB18030 fall back with an explicit mojibake warning.
    garbled_file = tmpdir / "garbled.srt"
    garbled_file.write_bytes("1\r\n00:00:01,000 --> 00:00:02,000\r\n".encode("utf-8") + b"\xff\xff\xff")
    page.set_input_files("#fileInput", str(garbled_file))
    wait_until(lambda: page.locator("#fileName").inner_text() == "garbled.srt", message="容错文件未能载入")
    assert page.locator("#fileMeta").inner_text() == "UTF-8 容错"
    assert "可能出现乱码" in last_toast(page)
    assert page.locator("#metricCount").inner_text() == "1"
    assert page.locator("#cueTableBody .cue-row").count() == 1

    # ASS file opens an in-page conversion confirmation; cancel leaves the project untouched.
    ass_file = tmpdir / "fansub.ass"
    ass_file.write_text(
        "[Script Info]\nTitle: test\nScriptType: v4.00+\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\nStyle: Default,Arial,20\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:02.50,Default,,0,0,0,,{\\an8}你好，第一句\n"
        "Comment: 0,0:00:02.50,0:00:03.00,Default,,0,0,0,,这是注释，不该导入\n"
        "Dialogue: 0,0:00:03.00,0:00:04.20,Default,,0,0,0,,{\\pos(10,20)}第二句\\N换行\n",
        encoding="utf-8"
    )
    page.set_input_files("#fileInput", str(ass_file))
    page.wait_for_timeout(200)
    assert page.locator("#assModal").is_visible()
    assert page.locator("#assFileName").inner_text() == "fansub.ass"
    assert page.locator("#assFormat").inner_text() == "ASS"
    assert page.locator("#assCount").inner_text() == "2 条"
    assert "Comment 1 行" in page.locator("#assStats").inner_text()
    assert "样式标签 2 行已剥离" in page.locator("#assStats").inner_text()
    assert "未发现重叠" in page.locator("#assDiagnostics").inner_text()
    preview_text = page.locator("#assPreview").inner_text()
    assert "00:00:01,000 → 00:00:02,500" in preview_text
    assert "你好，第一句" in preview_text and "第二句" in preview_text
    assert "{\\an8}" not in preview_text and "这是注释" not in preview_text
    assert page.locator("#fileName").inner_text() == "garbled.srt"
    page.click("#btnAssCancel")
    assert not page.locator("#assModal").is_visible()
    assert page.locator("#fileName").inner_text() == "garbled.srt"
    assert page.locator("#metricCount").inner_text() == "1"

    # Confirming converts ASS to SRT and hands it to the normal workspace.
    page.set_input_files("#fileInput", str(ass_file))
    page.wait_for_timeout(200)
    assert page.locator("#assModal").is_visible()
    page.click("#btnAssConfirm")
    wait_until(lambda: page.locator("#fileName").inner_text() == "fansub.srt", message="ASS 未转换为 fansub.srt")
    page.wait_for_timeout(150)
    assert page.locator("#metricCount").inner_text() == "2"
    assert page.locator("#cueTableBody .cue-row").count() == 2
    assert "ASS" in page.locator("#fileMeta").inner_text() and "SRT" in page.locator("#fileMeta").inner_text()
    assert "你好，第一句" in row_texts(page)[0] and "{\\an8}" not in row_texts(page)[0]
    assert "第二句 / 换行" in row_texts(page)[1]
    assert page.locator("#encodingSelect").is_enabled(), "ASS 转换后应可用手动编码重读"
    assert "转成 SRT 并载入" in last_toast(page)
    assert page.locator("#btnUndo").is_disabled()
    # The converted project can be timed and edited like any SRT.
    page.fill("#offsetInput", "0.5")
    page.click("#btnApplyOffset")
    page.wait_for_timeout(100)
    assert cell_time(page, 0, 2) == "00:00:01,500"
    page.click("#btnUndo")
    page.wait_for_timeout(80)
    assert cell_time(page, 0, 2) == "00:00:01,000"
    # Manual encoding re-read re-converts the original ASS bytes with the selected encoding.
    page.select_option("#encodingSelect", "utf-8")
    page.click("#btnReapplyEncoding")
    wait_until(lambda: "原始 ASS 并转成 SRT" in last_toast(page), message="ASS 手动重读转换未提示成功")
    assert page.locator("#fileMeta").inner_text() == "ASS · UTF-8 → SRT"
    assert page.locator("#metricCount").inner_text() == "2"

    # WebVTT is still rejected explicitly (no silent parsing).
    vtt_named_txt = tmpdir / "web-subtitle.txt"
    vtt_named_txt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n你好\n", encoding="utf-8")
    page.set_input_files("#fileInput", str(vtt_named_txt))
    page.wait_for_timeout(180)
    toast_text = last_toast(page)
    assert "当前仅支持 SRT / ASS / SSA；WebVTT 请先转 SRT。" in toast_text, toast_text
    assert page.locator("#fileName").inner_text() == "fansub.srt"

    # A drawing-heavy ASS with overlapping dialogue: counts empty drawings and warns about overlaps before import.
    drawing_file = tmpdir / "overlap-drawing.ass"
    drawing_file.write_text(
        "[Script Info]\nScriptType: v4.00+\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:03.50,Default,,0,0,0,,{\\an8}顶部注释一行\n"
        "Dialogue: 0,0:00:02.00,0:00:04.00,Default,,0,0,0,,{\\pos(10,20)}同时间另一层对白\n"
        "Dialogue: 0,0:00:05.00,0:00:06.00,Default,,0,0,0,,{\\p1}m 0 0 l 20 0 l 20 20{\\p0}\n"
        "Dialogue: 0,0:00:06.00,0:00:07.00,Default,,0,0,0,,{\\p1}m 10 10 l 30 30{\\p0}\n",
        encoding="utf-8"
    )
    page.set_input_files("#fileInput", str(drawing_file))
    page.wait_for_timeout(200)
    assert page.locator("#assModal").is_visible()
    stats_text = page.locator("#assStats").inner_text()
    assert "空对白 2 条（其中绘图清空 2 条）" in stats_text, stats_text
    diag_text = page.locator("#assDiagnostics").inner_text()
    assert "发现 1 处异常" in diag_text or "发现 2 处异常" in diag_text, diag_text
    assert "重叠" in diag_text and "待处理" in diag_text, diag_text
    page.click("#btnAssConfirm")
    wait_until(lambda: page.locator("#fileName").inner_text() == "overlap-drawing.srt", message="绘图/重叠 ASS 未转换为 SRT")
    page.wait_for_timeout(150)
    assert "预检发现" in last_toast(page) and "待处理" in last_toast(page), last_toast(page)
    assert int(page.locator("#metricIssues").inner_text()) >= 1
    assert page.locator("#assModal").is_hidden()

    # Encoding can be overridden inside the ASS modal without cancelling; a failed decode keeps the modal and current preview.
    gb_ass = tmpdir / "gb-encoding.ass"
    gb_ass.write_bytes(
        "[Script Info]\nScriptType: v4.00+\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,编码重转成功\n".encode("gb18030")
    )
    page.set_input_files("#fileInput", str(gb_ass))
    page.wait_for_timeout(200)
    assert page.locator("#assModal").is_visible()
    assert page.locator("#btnAssReapplyEncoding").is_enabled()
    page.select_option("#assEncodingSelect", "utf-8")
    page.click("#btnAssReapplyEncoding")
    page.wait_for_timeout(180)
    assert page.locator("#assModal").is_visible(), "编码重读失败时 ASS 弹窗应保持打开"
    assert "解码失败" in last_toast(page), last_toast(page)
    assert "编码重转成功" in page.locator("#assPreview").inner_text(), "失败的编码重读不应覆盖原预览"
    page.select_option("#assEncodingSelect", "gb18030")
    page.click("#btnAssReapplyEncoding")
    page.wait_for_timeout(180)
    assert page.locator("#assModal").is_visible()
    assert "GB18030" in page.locator("#assEncoding").inner_text()
    assert "重新读取并转换" in last_toast(page), last_toast(page)
    assert "编码重转成功" in page.locator("#assPreview").inner_text()
    page.click("#btnAssConfirm")
    wait_until(lambda: page.locator("#fileName").inner_text() == "gb-encoding.srt", message="弹窗内切换编码后未转换为 gb-encoding.srt")
    page.wait_for_timeout(120)
    assert page.locator("#fileMeta").inner_text() == "ASS · GB18030 → SRT"
    assert "编码重转成功" in row_texts(page)[0]
    page.set_input_files("#fileInput", str(ass_file))
    page.wait_for_timeout(180)
    page.click("#btnAssConfirm")
    wait_until(lambda: page.locator("#fileName").inner_text() == "fansub.srt", message="ASS 未转回 fansub.srt")
    page.wait_for_timeout(120)

    # A bad file leaves the current project untouched and shows an error.
    bad_file = tmpdir / "not-a-subtitle.txt"
    bad_file.write_text("这不是一份字幕文件", encoding="utf-8")
    page.set_input_files("#fileInput", str(bad_file))
    page.wait_for_timeout(200)
    assert "没有识别到 SRT 时间码" in last_toast(page)
    assert page.locator("#fileName").inner_text() == "fansub.srt"

    # Empty file is rejected.
    empty_file = tmpdir / "empty.srt"
    empty_file.write_bytes(b"")
    page.set_input_files("#fileInput", str(empty_file))
    page.wait_for_timeout(150)
    assert "文件是空的" in last_toast(page)
    assert page.locator("#fileName").inner_text() == "fansub.srt"

    # Oversized file is rejected before parsing.
    oversized = tmpdir / "huge.srt"
    oversized.write_bytes(b"0" * (20 * 1024 * 1024 + 1))
    page.set_input_files("#fileInput", str(oversized))
    page.wait_for_timeout(180)
    assert "超过 20 MB 上限" in last_toast(page)
    assert page.locator("#fileName").inner_text() == "fansub.srt"

    # Drag & drop import (synthetic DataTransfer).
    page.evaluate("""() => {
      const data = new DataTransfer();
      data.items.add(new File(['1\\n00:00:01,000 --> 00:00:02,000\\n拖拽进来的字幕'], 'dropped.srt', { type: 'text/plain' }));
      window.dispatchEvent(new DragEvent('dragenter', { dataTransfer: data, bubbles: true, cancelable: true }));
      window.__dropData = data;
    }""")
    assert page.locator("#dropOverlay").is_visible()
    page.evaluate("""() => {
      window.dispatchEvent(new DragEvent('dragover', { dataTransfer: window.__dropData, bubbles: true, cancelable: true }));
      window.dispatchEvent(new DragEvent('drop', { dataTransfer: window.__dropData, bubbles: true, cancelable: true }));
      delete window.__dropData;
    }""")
    wait_until(lambda: page.locator("#fileName").inner_text() == "dropped.srt", message="拖拽文件未能载入")
    assert page.locator("#metricCount").inner_text() == "1"
    assert "拖拽进来的字幕" in row_texts(page)[0]
    assert not page.locator("#dropOverlay").is_visible()

    # Dragging an SSA file also opens the in-page conversion flow before import.
    page.evaluate("""() => {
      const ssa = '[Script Info]\\nScriptType: v4.00\\n\\n[Events]\\nFormat: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\\nDialogue: Marked=0,0:00:01.00,0:00:02.00,Default,,0,0,0,,拖拽转换的SSA';
      const data = new DataTransfer();
      data.items.add(new File([ssa], 'dragged.ssa', { type: 'text/plain' }));
      window.dispatchEvent(new DragEvent('dragenter', { dataTransfer: data, bubbles: true, cancelable: true }));
      window.__dropData = data;
    }""")
    assert page.locator("#dropOverlay").is_visible()
    page.evaluate("""() => {
      window.dispatchEvent(new DragEvent('dragover', { dataTransfer: window.__dropData, bubbles: true, cancelable: true }));
      window.dispatchEvent(new DragEvent('drop', { dataTransfer: window.__dropData, bubbles: true, cancelable: true }));
      delete window.__dropData;
    }""")
    page.wait_for_selector("#assModal:not([hidden])")
    assert page.locator("#assFileName").inner_text() == "dragged.ssa"
    assert page.locator("#assFormat").inner_text() == "SSA"
    assert page.locator("#assCount").inner_text() == "1 条"
    assert "拖拽转换的SSA" in page.locator("#assPreview").inner_text()
    assert not page.locator("#dropOverlay").is_visible()
    page.click("#btnAssConfirm")
    wait_until(lambda: page.locator("#fileName").inner_text() == "dragged.srt", message="拖拽 SSA 未转换为 dragged.srt")
    page.wait_for_timeout(120)
    assert "拖拽转换的SSA" in row_texts(page)[0]
    assert "SSA" in page.locator("#fileMeta").inner_text() and "SRT" in page.locator("#fileMeta").inner_text()
    assert page.locator("#metricCount").inner_text() == "1"

    assert_no_js_errors(errors, "import/export")
    context.close()


def check_paste_modal(browser) -> None:
    context, page, errors, _ = make_page(browser)
    page.click("#btnPasteOpen")
    assert page.locator("#pasteModal").is_visible()
    assert page.evaluate("document.activeElement && document.activeElement.id") == "pasteArea"

    # Invalid paste keeps the modal open and reports a useful error.
    page.fill("#pasteArea", "随便写一些不是字幕的文字")
    page.click("#btnPasteLoad")
    page.wait_for_timeout(120)
    assert page.locator("#pasteModal").is_visible()
    assert "没有识别到 SRT 时间码" in page.locator("#toastHost").inner_text()
    assert "等待时间码" in page.locator("#pasteCount").inner_text()

    # Pasting ASS / SSA text offers the same in-page conversion before import.
    page.fill("#pasteArea", "[Script Info]\nTitle: test\n\n[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,粘贴转换的ASS")
    page.click("#btnPasteLoad")
    page.wait_for_selector("#assModal:not([hidden])")
    assert not page.locator("#pasteModal").is_visible()
    assert page.locator("#assFileName").inner_text() == "pasted-subtitle.ass"
    assert page.locator("#assEncodingSelect").is_disabled(), "粘贴 ASS 文本没有原始字节，弹窗内编码选择应禁用"
    assert page.locator("#btnAssReapplyEncoding").is_disabled(), "粘贴 ASS 文本没有原始字节，弹窗内重新转换应禁用"
    assert page.locator("#assFormat").inner_text() == "ASS"
    assert page.locator("#assCount").inner_text() == "1 条"
    assert "粘贴转换的ASS" in page.locator("#assPreview").inner_text()
    page.click("#btnAssConfirm")
    page.wait_for_selector("#workspaceView:not([hidden])")
    page.wait_for_timeout(150)
    assert page.locator("#fileName").inner_text() == "pasted-subtitle.srt"
    assert page.locator("#metricCount").inner_text() == "1"
    assert "粘贴转换的ASS" in row_texts(page)[0]
    assert page.locator("#encodingSelect").is_disabled(), "粘贴转换内容没有原始字节，编码重读应禁用"

    # Back to the landing view for regular SRT paste + Escape check.
    page.goto(INDEX.as_uri())
    page.wait_for_timeout(150)
    page.click("#btnPasteOpen")
    sample = "1\n00:00:01,000 --> 00:00:03,000\n粘贴进来的第一句\n\n2\n00:00:04,000 --> 00:00:05,500\n粘贴进来的第二句"
    page.fill("#pasteArea", sample)
    assert "识别到 2 个时间码行" in page.locator("#pasteCount").inner_text()
    # Ctrl+Enter loads the pasted text.
    page.press("#pasteArea", "Control+Enter")
    page.wait_for_selector("#workspaceView:not([hidden])")
    page.wait_for_timeout(150)
    assert not page.locator("#pasteModal").is_visible()
    assert page.locator("#fileName").inner_text() == "pasted-subtitle.srt"
    assert page.locator("#metricCount").inner_text() == "2"
    assert "粘贴进来的第二句" in row_texts(page)[1]

    # Escape closes a reopened modal (paste entry lives on the landing view).
    page.goto(INDEX.as_uri())
    page.wait_for_timeout(150)
    page.click("#btnPasteOpen")
    page.keyboard.press("Escape")
    assert not page.locator("#pasteModal").is_visible()
    assert_no_js_errors(errors, "paste")
    context.close()


def check_responsive(browser) -> None:
    # Mobile empty state and workspace.
    context = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, accept_downloads=True)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
    page.on("console", lambda msg: errors.append(f"console.error: {msg.text}") if msg.type == "error" else None)
    page.goto(INDEX.as_uri())
    page.wait_for_timeout(200)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "移动端首页出现横向溢出"
    assert page.locator("#btnPickFile").is_visible()
    page.screenshot(path=str(Path(tempfile.gettempdir()) / "subtitle-bench-mobile-empty.png"), full_page=True)

    page.click("#btnLoadDemo")
    page.wait_for_selector("#workspaceView:not([hidden])")
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "移动端工作台出现横向溢出"
    assert page.locator(".timeline-wrap").is_visible()
    assert page.locator("#btnTimelineIssues").is_visible()
    mobile_canvas_before = page.locator("#timelineCanvas").evaluate("c => c.toDataURL()")
    page.click("#btnTimelineIssues")
    assert page.locator("#btnTimelineIssues").get_attribute("aria-pressed") == "true"
    mobile_canvas_after = page.locator("#timelineCanvas").evaluate("c => c.toDataURL()")
    assert mobile_canvas_before != mobile_canvas_after, "手机端“只看异常”应重绘时间轴"
    page.click("#btnTimelineIssues")
    assert page.locator("#btnTimelineIssues").get_attribute("aria-pressed") == "false"
    assert page.locator("#btnShortcuts").is_visible()
    page.click("#btnShortcuts")
    assert page.locator("#shortcutsModal").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "手机端快捷键弹窗出现横向溢出"
    page.keyboard.press("Escape")
    assert not page.locator("#shortcutsModal").is_visible()
    # ASS conversion confirmation also fits on mobile without horizontal overflow.
    page.set_input_files("#fileInput", {
        "name": "mobile.ass",
        "mimeType": "text/plain",
        "buffer": "[Script Info]\nScriptType: v4.00+\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an8}手机端转换确认\n".encode("utf-8"),
    })
    page.wait_for_selector("#assModal:not([hidden])")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "手机端 ASS 转换弹窗出现横向溢出"
    assert page.locator("#assCount").inner_text() == "1 条"
    page.click("#btnAssCancel")
    assert not page.locator("#assModal").is_visible()
    assert page.locator("#cueTableBody .cue-row").count() == 14
    # Horizontal scrolling is confined to the table container.
    overflow = page.evaluate("""() => {
      const t = document.querySelector('#tableScroll');
      return { scroll: t.scrollWidth, client: t.clientWidth, top: t.getBoundingClientRect().top };
    }""")
    assert overflow["scroll"] >= overflow["client"]
    page.screenshot(path=str(Path(tempfile.gettempdir()) / "subtitle-bench-mobile-work.png"), full_page=True)
    page.locator(".inspector-panel").scroll_into_view_if_needed()
    page.locator('#cueTableBody .cue-row[data-id="c4"]').click()
    page.wait_for_timeout(400)
    assert page.locator("#inspectorBody").is_visible()
    page.locator("#inspectorBody").scroll_into_view_if_needed()
    page.screenshot(path=str(Path(tempfile.gettempdir()) / "subtitle-bench-mobile-inspector.png"))
    assert_no_js_errors(errors, "mobile")
    context.close()

    # Tablet layout: two-column grid, inspector spans below.
    context = browser.new_context(viewport={"width": 1024, "height": 900})
    page = context.new_page()
    page.goto(INDEX.as_uri())
    load_demo(page)
    page.wait_for_timeout(150)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "平板布局出现横向溢出"
    page.screenshot(path=str(Path(tempfile.gettempdir()) / "subtitle-bench-tablet.png"), full_page=True)
    context.close()


def main() -> int:
    executable = find_chromium()
    launch_kwargs = {"args": ["--no-sandbox", "--disable-gpu"]}
    if executable:
        launch_kwargs["executable_path"] = executable

    checks = [
        ("initial + demo", check_initial_and_demo),
        ("offset + undo/redo", check_offset_undo_redo),
        ("auto fixes", check_auto_fixes),
        ("remap + fps", check_remap_and_fps),
        ("inspector", check_inspector),
        ("search/filter/pagination", check_search_filter_pagination),
        ("import/export", check_import_export),
        ("paste modal", check_paste_modal),
        ("responsive", check_responsive),
    ]

    with tempfile.TemporaryDirectory(prefix="subtitle-bench-e2e-") as tmp:
        tmpdir = Path(tmp)
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs)
            total = 0
            for index, (name, fn) in enumerate(checks, 1):
                if fn in (check_search_filter_pagination, check_import_export):
                    fn(browser, tmpdir)
                else:
                    fn(browser)
                total = index
                print(f"[{index}/{len(checks)}] PASS  {name}")
            browser.close()
    print(f"\n全部 {total} 组浏览器测试通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())