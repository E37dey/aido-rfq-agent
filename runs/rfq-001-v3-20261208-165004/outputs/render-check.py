
import asyncio,sys
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        br=await p.chromium.launch(executable_path="/opt/pw-browsers/chromium_headless_shell-1243/chrome-headless-shell-linux64/chrome-headless-shell")
        pg=await br.new_page()
        for f in sys.argv[1:]:
            await pg.goto("file://"+f); out="/tmp/"+f.split("/")[-1]+".pdf"
            await pg.pdf(path=out,format="A4",prefer_css_page_size=True)
            print(out)
        await br.close()
asyncio.run(main())
