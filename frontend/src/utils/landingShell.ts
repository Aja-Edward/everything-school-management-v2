// index.html paints a static copy of the homepage hero (#landing-shell) above
// the app on the main domain's "/", so visitors see the page before the
// bundle has loaded. It must go as soon as the app shows a page of its own.

export const removeLandingShell = () => {
  document.getElementById('landing-shell')?.remove();
};
