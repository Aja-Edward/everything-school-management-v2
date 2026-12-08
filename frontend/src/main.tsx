import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App";
import { router } from "./routes";
import { removeLandingShell } from "./utils/landingShell";

async function bootstrap() {
  const rootElement = document.getElementById("root");
  if (!rootElement) throw new Error("Root element not found");

  createRoot(rootElement).render(
    <StrictMode>
      <App />
    </StrictMode>
  );

  document.getElementById("loader")?.remove();

  // A visitor can leave the homepage before its hero has mounted (the hero is
  // what removes index.html's static copy), so drop the copy on any other page.
  router.subscribe(({ location }) => {
    if (location.pathname !== "/") removeLandingShell();
  });
}

bootstrap().catch((error) => {
  console.error("Fatal: app failed to start", error);

  // Fail visibly rather than showing a blank screen
  document.getElementById("loader")?.remove();
  document.body.innerHTML = `
    <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;font-family:sans-serif;color:#555">
      <p>Something went wrong. Please refresh the page.</p>
    </div>
  `;
});