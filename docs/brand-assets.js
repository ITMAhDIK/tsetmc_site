(() => {
  const loader = document.getElementById('tloomberg-page-loader');
  if (!loader) return;
  const root = document.getElementById('root');
  let hidden = false;
  let observer = null;
  const hideLoader = () => {
    if (hidden) return;
    hidden = true;
    if (observer) observer.disconnect();
    loader.classList.add('is-hidden');
    loader.setAttribute('aria-hidden', 'true');
    window.setTimeout(() => loader.remove(), 190);
  };
  const checkRoot = () => {
    if (root && root.childElementCount > 0) {
      window.requestAnimationFrame(hideLoader);
      return true;
    }
    return false;
  };
  if (checkRoot()) return;
  if (root && 'MutationObserver' in window) {
    observer = new MutationObserver(checkRoot);
    observer.observe(root, { childList: true, subtree: true });
  }
  window.setTimeout(hideLoader, 5000);
})();
