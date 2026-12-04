"""Optional true browser smoke check. Requires Playwright and Chromium."""
import os
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    executable=os.getenv("CHROMIUM_EXECUTABLE")
    opts={"executable_path":executable} if executable else {}
    browser=p.chromium.launch(**opts)
    page=browser.new_page()
    errors=[]
    page.on("pageerror",lambda err:errors.append(str(err)))
    page.goto(os.getenv("APP_URL","http://127.0.0.1:8000"))
    expect(page.get_by_role("heading",name="商家经营分析工作台")).to_be_visible()
    page.get_by_role("button",name="载入样例订单").click()
    expect(page.get_by_text("导入成功 6 条；拒绝 2 条。")).to_be_visible()
    expect(page.get_by_text("¥980.00",exact=True)).to_be_visible()
    page.get_by_role("button",name="生成分析报告").click()
    expect(page.get_by_text("武汉 ¥-150.00",exact=False)).to_be_visible()
    page.get_by_label("开始").fill("2026-11-16")
    page.get_by_label("结束").fill("2026-11-22")
    page.get_by_role("button",name="生成分析报告").click()
    expect(page.get_by_text("缺少订单数据，不能把缺失窗口当成零。",exact=True)).to_be_visible()
    assert not errors,errors
    browser.close()
    print("PASS: React → FastAPI → SQL → LangGraph, including empty prior window.")
