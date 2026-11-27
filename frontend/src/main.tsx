import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";
import { HelperProvider } from "./components/Helper";
import { ToastProvider } from "./components/ui/kit";
import { typographer } from "./lib/format";
import { SessionProvider } from "./lib/session";
import "./styles.css";

const root = document.getElementById("root")!;

/* Неразрывные пробелы ставятся при выводе: в текстах и данных с сервера их нет. */
const TYPO_TAGS = "h1,h2,h3,p,li,small,dd,summary";
function typeset(node: Node) {
  if (node.nodeType === Node.TEXT_NODE) {
    const parent = node.parentElement;
    if (!parent?.closest(TYPO_TAGS) || parent.closest("input,textarea,select,option,code,pre,.paper")) return;
    const next = typographer(node.nodeValue ?? "");
    if (next !== node.nodeValue) node.nodeValue = next;
    return;
  }
  node.childNodes.forEach(typeset);
}
new MutationObserver((records) => {
  for (const record of records) {
    if (record.type === "characterData") typeset(record.target);
    else record.addedNodes.forEach(typeset);
  }
}).observe(root, { childList: true, subtree: true, characterData: true });

createRoot(root).render(
  <StrictMode>
    <BrowserRouter>
      <SessionProvider>
        <ToastProvider>
          <HelperProvider>
            <App />
          </HelperProvider>
        </ToastProvider>
      </SessionProvider>
    </BrowserRouter>
  </StrictMode>,
);
