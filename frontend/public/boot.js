/* Серверная разметка нужна поисковикам и браузерам без JavaScript. Остальным сразу показываем приложение, без мелькания. */
document.documentElement.classList.add("js");
/* Старые ссылки вида /#/login из писем и закладок ведут на обычные адреса. */
if (location.hash.indexOf("#/") === 0) location.replace(location.hash.slice(1) || "/");
/* Тема ставится до отрисовки, чтобы страница не мигала белым. «Как в системе» следует за настройкой системы. */
(function () {
  var saved = "system";
  try { saved = localStorage.getItem("liga-theme") || "system"; } catch (e) {}
  /* С 2.2.0 тем две. Прежние «чёрная» и «Бумага» с «контрастной» приводятся к тёмной и светлой. */
  if (saved === "black") saved = "dark";
  else if (saved !== "light" && saved !== "dark") saved = "system";
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function apply(choice) {
    var theme = choice === "system" ? (media && media.matches ? "dark" : "light") : choice;
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.setAttribute("data-theme-choice", choice);
  }
  apply(saved);
  if (media && media.addEventListener) media.addEventListener("change", function () {
    if (document.documentElement.getAttribute("data-theme-choice") === "system") apply("system");
  });
  window.__ligaTheme = apply;
})();
