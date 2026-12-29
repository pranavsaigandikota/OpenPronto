// Shows the setup steps for the visitor's computer, and the still picture to people who asked for less motion.
const platformButtons = [...document.querySelectorAll('[data-platform]')];
function choosePlatform(platform, detected = false) {
  const isMac = platform === 'mac';
  platformButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.platform === platform)));
  document.querySelectorAll('[data-guide]').forEach(guide => { guide.hidden = guide.dataset.guide !== platform; });
  document.querySelector('#platform-suggestion').textContent = detected ? `This looks like ${isMac ? 'a Mac' : 'a Windows PC'}. You can switch.` : '';
  const main = document.querySelector('#hero-install');
  const onWindows = !isMac && !/android|iphone|ipad/i.test(navigator.userAgent);
  main.textContent = onWindows ? 'Download for Windows' : isMac ? 'Mac status' : 'How to install on Windows';
  main.href = onWindows ? 'https://github.com/pranavsaigandikota/OpenPronto/releases/latest/download/OpenProntoSetup.exe' : '#install';
}
platformButtons.forEach(button => button.addEventListener('click', () => choosePlatform(button.dataset.platform)));
const platformName = navigator.userAgentData?.platform || navigator.platform || navigator.userAgent;
choosePlatform(/mac/i.test(platformName) ? 'mac' : 'windows', /mac|win/i.test(platformName));

const phoneToggle = document.querySelector('#phone-tutorial-toggle');
phoneToggle.addEventListener('click', () => {
  const tutorial = document.querySelector('#phone-tutorial');
  tutorial.hidden = !tutorial.hidden;
  phoneToggle.setAttribute('aria-expanded', String(!tutorial.hidden));
});
