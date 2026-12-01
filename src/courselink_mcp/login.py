import asyncio
from .browser import BrowserSession
from .config import Config


async def login():
    browser = BrowserSession(Config.load())
    try:
        await browser.start()
        await browser.open_login()
        print(f'Sign in to {browser.config.school_label} in the separate Chromium window and complete MFA. '
              'The window closes after the session is saved.', flush=True)
        while True:
            status = await browser.keepalive()
            if status['state'] == 'authenticated':
                print('Brightspace session saved. Ready to start the service.', flush=True)
                return
            await asyncio.sleep(5)
    finally:
        await browser.close()


if __name__ == '__main__':
    asyncio.run(login())
