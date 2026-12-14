"""Opt-in Edge tests. Both media flags enforce synthetic input only."""

import os
import re

import av
import pytest

pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(
        os.getenv("LIPTRACE_UI_TESTS") != "1", reason="Set LIPTRACE_UI_TESTS=1 to test installed Edge"
    ),
]
playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser(installed, tmp_path_factory):
    recording = tmp_path_factory.mktemp("camera") / "muted.y4m"
    with av.open(str(installed / "zh.mp4")) as src, recording.open("wb") as dest:
        w, h = 624, 504
        dest.write(f"YUV4MPEG2 W{w} H{h} F25:1 Ip A1:1 C420jpeg\n".encode())
        for f in src.decode(video=0):
            dest.write(b"FRAME\n")
            dest.write(f.reformat(w, h, "yuv420p").to_ndarray().tobytes())
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            channel="msedge",
            args=[
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
                "--use-file-for-fake-video-capture=" + str(recording),
            ],
        )
        try:
            yield browser
        finally:
            browser.close()


def browser_page(service, browser):
    errors = []
    external = []
    ctx = browser.new_context(accept_downloads=True, locale="zh-CN")
    pg = ctx.new_page()
    pg.set_default_timeout(90000)
    pg.on("pageerror", lambda err: errors.append(str(err)))
    pg.on(
        "request",
        lambda req: (
            external.append(req.url) if not req.url.startswith((service, "blob:", "data:")) else None
        ),
    )
    try:
        pg.goto(service, wait_until="networkidle")
        yield pg
    finally:
        ctx.close()
        assert not errors and not external


@pytest.fixture
def proof_page(fixture_service, browser):
    yield from browser_page(fixture_service, browser)


def test_link_import_timeline_reselect_and_reset(proof_page, installed, tmp_path):
    pg = proof_page
    calls = []
    pg.on("request", lambda r: calls.append(r.url.split("/")[-1]))
    pg.locator("#correct").uncheck()
    pg.evaluate("""() => {
        const input = new DataTransfer()
        input.setData("text/plain","【测试分享】 https://b23.tv/demo?share_source=private")
        document.body.dispatchEvent(new ClipboardEvent("paste",{bubbles:true,clipboardData:input}))
    }""")
    assert pg.locator("#linkDialog").is_visible()
    assert "b23.tv" in pg.locator("#videoLink").input_value()
    assert not any(url.startswith("link?") for url in calls)
    pg.locator("#linkTo").fill("01:37")
    pg.locator("#linkTo").press("Enter")
    pg.wait_for_selector("#run:enabled")
    assert pg.locator("#videoLink").input_value() == ""
    assert not any("b23.tv" in url or "private" in url or url.startswith("analyse?") for url in calls)
    assert "P3" in pg.locator("#filename").inner_text()
    assert pg.locator("#from").input_value() == "90"
    assert pg.locator("#clock").inner_text().startswith("01:30")
    pg.locator("#relink").click()
    assert pg.locator("#videoLink").input_value() == "https://www.bilibili.com/video/BV1000000001/?p=3"
    pg.locator("#linkFrom").fill("1:30")
    pg.locator("#linkTo").fill("01:40:00")
    pg.locator("#loadLink").click()
    pg.wait_for_selector("#linkError:visible")
    assert "5 分钟" in pg.locator("#linkError").inner_text()
    pg.locator("#linkTo").fill("1:36")
    pg.locator("#loadLink").click()
    pg.wait_for_selector("#linkDialog", state="hidden")
    assert pg.locator("#to").input_value() == "96"
    pg.locator("#run:enabled").click()
    pg.wait_for_selector(".row textarea")
    assert pg.locator(".stamp").first.inner_text().startswith("01:3")
    pg.locator(".stamp").first.click()
    assert pg.evaluate("video.currentTime < 7")
    pg.locator("#export").click()
    with pg.expect_download() as result:
        pg.locator("#srt").click()
    path = tmp_path / "linked.srt"
    result.value.save_as(path)
    assert re.match(r"1\n00:01:3[0-6],\d{3} --> 00:01:3[0-6],", path.read_text("utf-8"))
    pg.locator("#file").set_input_files(installed / "zh.mp4")
    pg.wait_for_selector("#run:enabled")
    assert pg.locator("#from").input_value() == "0" and pg.locator("#relink").is_hidden()
    assert pg.locator("#clock").inner_text().startswith("00:00")
    assert pg.evaluate("S.offset===0 && !S.sourcePage && !S.report")


def test_link_stop_failure_and_preserve_draft(proof_page):
    pg = proof_page
    pg.locator("#correct").uncheck()
    pg.locator("#sampleZh").click()
    pg.locator("#run:enabled").click()
    area = pg.locator(".row textarea").first
    area.fill("保留手改字幕")
    pg.locator("#linkAgain").click()
    pg.locator("#videoLink").fill("av333")
    pg.locator("#loadLink").click()
    pg.locator("#stay").click()
    assert pg.locator("#linkDialog").is_visible()
    pg.locator("#loadLink").click()
    pg.locator("#proceed").click()
    pg.wait_for_selector("#linkError:visible")
    assert "过期" in pg.locator("#linkError").inner_text()
    assert area.input_value() == "保留手改字幕" and pg.locator("#videoLink").input_value() == "av333"
    pg.locator("#videoLink").fill("av222")
    pg.locator("#loadLink").click()
    pg.locator("#proceed").click()
    pg.wait_for_selector("#linkProgress:visible")
    pg.wait_for_function("()=>document.getElementById('linkPhase').textContent.includes('载入视频画面')")
    pg.keyboard.press("Escape")
    pg.wait_for_selector("#linkDialog", state="hidden")
    assert area.input_value() == "保留手改字幕" and pg.locator("#run").is_enabled()
    assert pg.locator("#videoLink").input_value() == ""
    assert pg.locator("#filename").inner_text() == "普通话祝福.mp4"
    pg.locator("#linkAgain").click()
    pg.locator("#videoLink").fill("https://b23.tv/demo")
    pg.locator("#loadLink").click()
    pg.locator("#proceed").click()
    pg.wait_for_selector("#linkDialog", state="hidden")
    assert not area.count() and pg.locator("#run").is_enabled()


@pytest.fixture
def page(service, browser, offline_model):
    for pg in browser_page(service, browser):
        pg.locator("#modelSettings").click()
        pg.locator("[data-provider=local]").click()
        pg.locator("#applyProof").click()
        assert "Qwen" in pg.locator("#modelLabel").inner_text()
        yield pg


def test_edit_export_and_recover(page, installed, tmp_path):
    assert page.locator("#correct").is_checked()
    page.locator("#file").set_input_files(installed / "zh.mp4")
    page.locator("#run:enabled").click()
    page.wait_for_selector(".row textarea")
    area = page.locator(".row textarea").first
    assert "身体健康" in area.input_value()
    draft = area.input_value()
    assert "Qwen" in page.locator("#correctionStatus").inner_text()
    assert page.locator(".versions").is_hidden()
    page.get_by_role("button", name="对照原文").first.click()
    versions = page.locator(".versions p")
    original = versions.first.inner_text()
    assert original != draft and versions.last.inner_text() == draft
    assert "新春" in draft and "青春" in original
    assert page.locator(".versions mark").count() >= 2
    assert page.locator("#caption").inner_text() == draft
    # Inspect the copy payload without modifying the user's clipboard.
    page.evaluate(
        """() => Object.defineProperty(navigator, 'clipboard', {
            configurable: true, value: {writeText: async text => {window.copyValue = text}}
        })"""
    )
    page.locator("#copy").click()
    assert page.evaluate("window.copyValue") == draft
    page.get_by_role("button", name="恢复原文", exact=True).first.click()
    assert area.input_value() == page.locator("#caption").inner_text() == original
    page.locator("#copy").click()
    assert page.evaluate("window.copyValue") == original
    page.get_by_role("button", name="采用纠错稿").first.click()
    assert area.input_value() == draft
    page.locator("#correct").uncheck()
    assert "下次识别将关闭" in page.locator("#toast").inner_text()
    assert area.input_value() == draft and page.locator("#caption").inner_text() == draft
    page.locator("#correct").check()
    page.locator("#export").click()
    with page.expect_download() as info:
        page.locator("#srt").click()
    corrected = tmp_path / "corrected.srt"
    info.value.save_as(corrected)
    assert corrected.read_text("utf-8").endswith(draft + "\n")
    page.get_by_role("button", name="逐字回放").first.click()
    tokens = page.locator(".cueButtons button")
    assert "".join(tokens.all_text_contents()) == original
    middle = tokens.count() // 2
    tokens.nth(middle).click()
    page.wait_for_function("()=>!video.paused")
    page.wait_for_function("()=>video.paused")
    assert 0 < page.evaluate("video.currentTime") < page.evaluate("video.duration")
    page.locator(".rowtail .link").first.click()
    option = page.locator(".alts button").first
    alternate = option.inner_text()
    option.click()
    assert area.input_value() == alternate != draft
    page.locator(".rowtail .link").nth(1).click()
    assert area.input_value() == draft
    area.fill("新春愉快，身体健康！")
    assert page.locator(".cueButtons").is_hidden()
    page.locator("#export").click()
    with page.expect_download() as info:
        page.locator("#proofTxt").click()
    comparison = tmp_path / "versions.txt"
    info.value.save_as(comparison)
    saved = comparison.read_text("utf-8")
    assert "【识别原文】" + original in saved
    assert "【纠错稿】" + draft in saved
    assert "【当前字幕】" + area.input_value() in saved
    area.fill("")
    assert page.locator("#copy").is_disabled()
    page.locator("#export").click()
    assert page.locator("#txt").is_disabled() and page.locator("#srt").is_disabled()
    with page.expect_download() as info:
        page.locator("#proofTxt").click()
    cleared = tmp_path / "cleared.txt"
    info.value.save_as(cleared)
    restored = cleared.read_text("utf-8")
    assert "【当前字幕】（已清空）" in restored and original in restored and draft in restored
    area.fill("新春愉快，身体健康！")
    page.locator("#clear").click()
    page.locator("#stay").click()
    for kind in ["txt", "srt"]:
        page.locator("#export").click()
        with page.expect_download() as info:
            page.locator("#" + kind).click()
        path = tmp_path / ("out." + kind)
        info.value.save_as(path)
        value = path.read_text("utf-8")
        assert value.endswith(area.input_value() + "\n")
        if kind == "srt":
            assert re.match(r"1\n00:00:00,\d{3} --> 00:00:0[67],\d{3}\n", value)
    page.locator("#clear").click()
    page.locator("#proceed").click()
    page.wait_for_selector("#openFile:visible")
    assert page.evaluate("!document.querySelector('video').src")


def record_with_fake_camera(page):
    page.locator("#openCamera").click()
    page.wait_for_selector("#record:visible")
    assert page.evaluate("video.srcObject.getAudioTracks().length===0")
    page.evaluate("window.inputTrack=video.srcObject.getVideoTracks()[0]")
    page.locator("#record").click()
    page.wait_for_timeout(5300)
    page.locator("#record").click()
    page.wait_for_selector("#saveRecording:visible")
    assert page.evaluate("inputTrack.readyState") == "ended"
    page.locator("#run:enabled").click()
    page.wait_for_selector("textarea:visible")
    assert page.locator("textarea").first.input_value()


def test_simulated_camera(page):
    record_with_fake_camera(page)
    assert "Qwen" in page.locator("#correctionStatus").inner_text()


def test_denied_camera_preserves_import(page):
    page.evaluate(
        "() => {navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException('Denied','NotAllowedError')}}"
    )
    page.locator("#openCamera").click()
    page.wait_for_selector("#error:visible")
    assert "权限" in page.locator("#error").inner_text()
    assert page.locator("#openFile").is_enabled()


def test_cancel_proofreader_and_switch_off(page):
    page.locator("#sampleZh").click()
    page.locator("#run:enabled").click()
    page.wait_for_function("()=>document.getElementById('phase').textContent.includes('大模型')")
    assert page.locator("#correct").is_disabled()
    assert page.locator("#report").is_hidden() and not page.locator(".row textarea").count()
    page.locator("#abort").click()
    page.wait_for_selector("#run:enabled")
    assert page.locator("#report").is_hidden()
    page.locator("#correct").uncheck()
    page.locator("#run").click()
    page.wait_for_selector(".row textarea")
    assert "关闭" in page.locator("#correctionStatus").inner_text()
    assert not page.locator(".versions").count()
    assert "青春" in page.locator(".row textarea").first.input_value()


def test_cancel_restart_and_responsive_controls(page):
    for width in [320, 390, 768, 1024, 1280]:
        page.set_viewport_size({"width": width, "height": 810})
        assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
    page.locator("#sampleEn").click()
    page.locator("#run:enabled").click()
    page.wait_for_selector("#working:visible")
    page.wait_for_timeout(350)
    page.locator("#abort").click()
    page.locator("#run:enabled").click()
    page.wait_for_selector(".row textarea")
    assert "technology" in page.locator("textarea").first.input_value()
    page.get_by_role("button", name="逐词回放").first.click()
    assert "technology" in page.locator(".cueButtons button").all_text_contents()


def test_choices_are_independent_of_free_text(page):
    correct = "衷心祝愿大家在新的一年里新春愉快身体健康"
    unrelated = "今天下午我们在图书馆门口见面记得带上雨伞"
    page.locator("#sampleZh").click()
    page.locator("#shortlist").click()
    text = page.locator("#phraseInput")
    text.fill("你好\n你好")
    page.locator("#usePhrases").click()
    assert page.locator("#phraseError").is_visible()
    text.fill(unrelated + "\n" + correct)
    page.locator("#usePhrases").click()
    page.locator("#run:enabled").click()
    page.wait_for_selector(".comparison:visible")
    assert page.locator(".comparison strong").inner_text() == correct
    area = page.locator(".row textarea").first
    initial = area.input_value()
    assert "祝愿" in initial
    page.locator(".comparison button").click()
    assert area.input_value() == correct
    if initial != correct:
        page.locator(".rowtail").get_by_role("button", name=re.compile("恢复")).first.click()
        assert area.input_value() == initial
    page.locator("#shortlist").click()
    text.fill("今天下午一起去吃火锅\n明天上午要参加开学典礼")
    page.locator("#usePhrases").click()
    page.locator("#run:enabled").click()
    page.wait_for_selector("#working:visible")
    page.wait_for_selector(".comparison:visible")
    assert not page.locator(".comparison strong").count()
    assert area.input_value() == initial


def configure_online(pg, remember=False, key="fixture-only-do-not-use-as-a-key"):
    pg.locator("#modelSettings").click()
    pg.locator("#apiKey").fill(key)
    pg.locator("#rememberKey").set_checked(remember)
    pg.locator("#applyProof").click()
    pg.wait_for_selector("#proofDialog", state="hidden")
    assert pg.locator("#apiKey").input_value() == ""
    assert "在线" in pg.locator("#keyBadge").inner_text()


def test_online_simulated_camera(proof_page):
    configure_online(proof_page)
    record_with_fake_camera(proof_page)
    assert "DeepSeek V4.1 Flash" in proof_page.locator("#correctionStatus").inner_text()
    assert proof_page.locator("textarea").first.input_value().endswith("。")


def test_link_online_correction_does_not_send_link(proof_page, tmp_path):
    pg = proof_page
    configure_online(pg)
    pg.locator("#openLink").click()
    pg.locator("#videoLink").fill("https://b23.tv/demo?share_session_id=private_test_tag")
    pg.locator("#loadLink").click()
    pg.wait_for_selector("#topic:visible")
    pg.locator("#topic").fill("春节致辞")
    pg.locator("#run:enabled").click()
    pg.wait_for_selector(".row .proofState.inferred")
    assert "语义还原" in pg.locator("#correctionStatus").inner_text()
    assert "新春" in pg.locator(".row textarea").first.input_value()
    pg.locator("#export").click()
    with pg.expect_download() as info:
        pg.locator("#proofTxt").click()
    saved = tmp_path / "linked-review.txt"
    info.value.save_as(saved)
    text = saved.read_text("utf-8")
    assert "00:01:3" in text and "【推测稿】" in text and "private_test_tag" not in text
    pg.locator("#clear").click()
    pg.locator("#proceed").click()
    pg.wait_for_selector("#openLink:visible")
    assert pg.locator("#topic").input_value() == "" and not pg.evaluate("S.sourcePage")


def test_semantic_hint_recovery_export_and_isolation(proof_page, tmp_path):
    pg = proof_page
    configure_online(pg)
    style = pg.locator("#readingStyle")
    hint = pg.locator("#topic")
    assert style.input_value() == "meaning" and not hint.is_visible()
    pg.locator("#sampleZh").click()
    pg.wait_for_selector("#topic:visible")
    hint.fill("春节致辞")
    for width in (320, 390, 570, 768, 901, 1280):
        pg.set_viewport_size({"width": width, "height": 800})
        assert pg.evaluate("document.body.scrollWidth<=innerWidth")
    with pg.expect_request("**/analyse?*") as req:
        pg.locator("#run:enabled").click()
    assert "x-liptrace-topic" in req.value.headers and "topic" not in req.value.url
    pg.wait_for_selector(".row .proofState.inferred")
    assert "语义还原" in pg.locator("#correctionStatus").inner_text()
    assert "已参考场景提示" in pg.locator("#correctionStatus").inner_text()
    assert pg.locator(".uncertain span").inner_text() == "新春"
    area = pg.locator(".row textarea").first
    draft = area.input_value()
    assert "新春" in draft and "青春" not in draft
    pg.get_by_role("button", name="对照原文").first.click()
    pg.get_by_role("button", name="恢复原文", exact=True).first.click()
    assert "青春" in area.input_value() and pg.locator(".uncertain").is_hidden()
    pg.get_by_role("button", name="采用推测稿", exact=True).first.click()
    assert area.input_value() == draft and pg.locator(".uncertain").is_visible()
    pg.locator("#export").click()
    with pg.expect_download() as info:
        pg.locator("#proofTxt").click()
    target = tmp_path / "report.txt"
    info.value.save_as(target)
    report = target.read_text("utf-8")
    assert "【推测稿】" + draft in report and "【草稿待核对】新春" in report
    assert "青春" in report and "春节致辞" not in report
    pg.locator("#export").click()
    with pg.expect_download() as info:
        pg.locator("#srt").click()
    subtitle = tmp_path / "report.srt"
    info.value.save_as(subtitle)
    clean = subtitle.read_text("utf-8")
    assert draft in clean and "推测" not in clean and "待核对" not in clean
    style.select_option("literal")
    assert not hint.is_visible() and area.input_value() == draft
    with pg.expect_request("**/analyse?*") as req:
        pg.locator("#run:enabled").click()
    assert "x-liptrace-topic" not in req.value.headers
    pg.wait_for_function(
        "()=>document.querySelector('#correctionStatus').textContent.includes('保守校对')"
    )
    assert "青春" in area.input_value()
    pg.locator("#correct").uncheck()
    assert not style.is_visible() and not hint.is_visible()
    pg.locator("#correct").check()
    style.select_option("meaning")
    pg.locator("#clear").click()
    pg.locator("#proceed").click()
    pg.wait_for_selector("#openFile:visible")
    assert hint.input_value() == "" and not hint.is_visible()
    assert pg.evaluate("localStorage.length===0 && sessionStorage.length===0")


def test_cancelling_online_keeps_hold_and_allows_immediate_local_result(proof_page):
    pg = proof_page
    configure_online(pg, key="slow-test-for-cancellation")
    pg.locator("#sampleZh").click()
    pg.locator("#run:enabled").click()
    pg.wait_for_function("()=>document.querySelector('#phase').textContent.includes('DeepSeek')")
    pg.wait_for_function("async()=> (await (await fetch('status')).json()).budget.held>0")
    pg.locator("#abort").click()
    pg.wait_for_selector("#run:enabled")
    assert pg.locator("#report").is_hidden()
    pg.locator("#modelSettings").click()
    assert "预留" in pg.locator("#budgetSummary").inner_text()
    pg.locator("#skipProof").click()
    pg.locator("#run:enabled").click()
    pg.wait_for_selector(".row textarea")
    assert "青春" in pg.locator(".row textarea").first.input_value()
    assert "关闭" in pg.locator("#correctionStatus").inner_text()


def test_server_rejecting_secret_yields_exportable_raw_result(proof_page):
    pg = proof_page
    configure_online(pg, key="simulated-revoked-secret")
    pg.locator("#sampleEn").click()
    pg.locator("#run:enabled").click()
    pg.wait_for_selector(".row textarea")
    assert "密钥无效" in pg.locator("#warnings").inner_text()
    assert "simulated-revoked-secret" not in pg.locator("body").inner_text()
    assert "technology" in pg.locator(".row textarea").first.input_value()
    assert "未校对" in pg.locator("#correctionStatus").inner_text()
    assert pg.locator("#copy").is_enabled() and pg.locator("#export").is_enabled()
    pg.locator("#modelSettings").click()
    assert pg.locator("#budgetBar").evaluate("e=>e.value===0")


def test_settings_do_not_echo_key_or_silently_raise_budget(proof_page):
    pg = proof_page
    assert pg.locator("#correct").is_checked()
    assert pg.locator("#modelLabel").inner_text() == "DeepSeek V4.1 Flash"
    pg.locator("#modelSettings").click()
    for width in (320, 390, 570, 768, 901, 1280):
        pg.set_viewport_size({"width": width, "height": 760})
        assert pg.evaluate(
            "document.body.scrollWidth<=innerWidth && proofDialog.scrollWidth<=proofDialog.clientWidth"
        )
    assert "¥2.00" in pg.locator("#budgetSummary").inner_text()
    pg.locator("#apiKey").fill("invalid-test-key-never-in-errors")
    pg.locator("#verifyKey").click()
    pg.wait_for_function("()=>document.querySelector('#keyMessage').textContent.includes('密钥无效')")
    assert "invalid-test-key" not in pg.locator("body").inner_text()
    pg.locator("#apiKey").fill("fixture-only-do-not-use-as-a-key")
    pg.locator("#verifyKey").click()
    pg.wait_for_function("()=>document.querySelector('#keyMessage').textContent.includes('已连接')")
    assert "留空时" in pg.locator("#keyState").inner_text()
    pg.locator("#closeProof").click()
    assert pg.locator("#apiKey").input_value() == ""
    # No wait for the asynchronously dispatched HTMLDialogElement close event.
    assert pg.evaluate("""() => {
        const key=document.getElementById('apiKey')
        const open=document.getElementById('modelSettings')
        open.click()
        key.value='test-only-entry'
        document.getElementById('closeProof').click()
        if (key.value!=='') return false
        open.click()
        key.value='second-test-entry'
        return true
    }""")
    pg.wait_for_function("()=>document.getElementById('proofDialog').open")
    assert pg.locator("#apiKey").input_value() == "second-test-entry"
    pg.keyboard.press("Escape")
    pg.wait_for_selector("#proofDialog", state="hidden")
    assert pg.locator("#apiKey").input_value() == ""
    configure_online(pg, remember=(os.name == "nt"))
    pg.reload(wait_until="networkidle")
    pg.locator("#modelSettings").click()
    assert pg.locator("#apiKey").input_value() == ""
    assert ("加密" if os.name == "nt" else "本次") in pg.locator("#keyState").inner_text()
    assert pg.evaluate("localStorage.length===0 && sessionStorage.length===0")
    pg.locator("#editBudget").click()
    pg.locator("#budgetLimit").fill("0.025")
    pg.locator("#saveLimit").click()
    assert "两位" in pg.locator("#keyMessage").inner_text()
    pg.locator("#budgetLimit").fill("0.01")
    pg.locator("#saveLimit").click()
    pg.wait_for_selector("#limitEditor", state="hidden")
    assert "¥0.01" in pg.locator("#budgetSummary").inner_text()
    pg.locator("#editBudget").click()
    pg.locator("#budgetLimit").fill("1")
    pg.locator("#saveLimit").click()
    pg.locator("#stay").click()
    assert "¥0.01" in pg.locator("#budgetSummary").inner_text()
    pg.locator("#saveLimit").click()
    pg.locator("#proceed").click()
    pg.wait_for_selector("#limitEditor", state="hidden")
    assert "¥1.00" in pg.locator("#budgetSummary").inner_text()
    pg.locator("#forgetKey").click()
    pg.locator("#proceed").click()
    pg.wait_for_selector("#forgetKey", state="hidden")
    assert "留空时" in pg.locator("#keyState").inner_text()
    assert "¥1.00" in pg.locator("#budgetSummary").inner_text()


@pytest.mark.parametrize("language", ["zh", "en"])
def test_online_before_display_with_real_visual_model_and_fixture_api(proof_page, installed, language):
    pg = proof_page
    configure_online(pg)
    if language == "en":
        pg.locator("#sampleEn").click()
    else:
        pg.locator("#file").set_input_files(installed / "zh.mp4")
        pg.locator("#shortlist").click()
        pg.locator("#phraseInput").fill("记得带上雨伞\n明天一起看球")
        pg.locator("#usePhrases").click()
    pg.locator("#run:enabled").click()
    pg.wait_for_function("()=>document.querySelector('#phase').textContent.includes('DeepSeek')")
    assert pg.locator("#report").is_hidden() and pg.locator("#modelSettings").is_disabled()
    pg.wait_for_selector(".row textarea")
    status = pg.locator("#correctionStatus").inner_text()
    assert "DeepSeek V4.1 Flash" in status and "¥0.00065" in status
    area = pg.locator(".row textarea").first
    draft = area.input_value()
    assert draft.endswith("." if language == "en" else "。")
    pg.get_by_role("button", name="对照原文").first.click()
    raw = pg.locator(".versions p").first.inner_text()
    assert ("technology" if language == "en" else "身体健康") in raw
    assert draft != raw
    pg.get_by_role("button", name="恢复原文", exact=True).first.click()
    assert area.input_value() == raw
    pg.locator("#modelSettings").click()
    assert "¥0.00065" in pg.locator("#budgetSummary").inner_text()
    assert "预留" not in pg.locator("#budgetSummary").inner_text()


def test_no_key_single_attempt_and_budget_stop(proof_page):
    pg = proof_page
    pg.locator("#sampleZh").click()
    pg.locator("#run:enabled").click()
    assert pg.locator("#proofDialog").is_visible() and pg.locator("#working").is_hidden()
    pg.locator("#skipProof").click()
    pg.wait_for_selector(".row textarea")
    raw = pg.locator(".row textarea").first.input_value()
    assert "青春" in raw and pg.locator("#correct").is_checked()
    assert "关闭" in pg.locator("#correctionStatus").inner_text()
    configure_online(pg)
    pg.locator("#modelSettings").click()
    pg.locator("#editBudget").click()
    pg.locator("#budgetLimit").fill("0")
    pg.locator("#saveLimit").click()
    pg.wait_for_selector("#limitEditor", state="hidden")
    pg.locator("#applyProof").click()
    pg.locator("#run:enabled").click()
    pg.wait_for_function("()=>document.querySelector('#warnings').textContent.includes('累计预算')")
    assert pg.locator(".row textarea").first.input_value() == raw
    assert "未校对" in pg.locator("#correctionStatus").inner_text()
    assert pg.locator("#proofTxt").is_hidden()
