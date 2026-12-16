// generate.js - the "Generate report" button (Step 8A), on the alert list and the case page.
//  1. If the alert already has a draft, ask first: "A draft already exists ... Generate a new one?"
//  2. On Generate: disable every Generate button at once and show "Generating..." (no double clicks).
//     The server ALSO refuses a second run for the same alert, so this is only the friendly part.
//  3. When the page comes back (Back button, or after a failed run), the buttons work again.
(function () {
  var dialog = document.getElementById("confirm-generate");
  var working = document.getElementById("working");
  var waiting = null;   // the form waiting for the analyst's answer

  function buttons() { return document.querySelectorAll(".generate-form button"); }

  function start(form) {
    form.dataset.busy = "1";
    if (working) working.hidden = false;
    buttons().forEach(function (b) { b.disabled = true; });
    form.submit();   // submit() does not run the "submit" handler again
  }

  document.querySelectorAll(".generate-form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (form.dataset.busy) return;                       // already sent
      if (form.dataset.confirm) {
        if (dialog && dialog.showModal) { waiting = form; dialog.showModal(); return; }
        if (!window.confirm("A draft already exists for this alert. Generate a new one?")) return;
      }
      start(form);
    });
  });

  if (dialog) {
    dialog.addEventListener("click", function (event) {
      var answer = event.target.getAttribute("data-answer");
      if (!answer) return;
      dialog.close();
      if (answer === "generate" && waiting) start(waiting);
      waiting = null;
    });
  }

  window.addEventListener("pageshow", function () {
    if (working) working.hidden = true;
    document.querySelectorAll(".generate-form").forEach(function (f) { delete f.dataset.busy; });
    buttons().forEach(function (b) { b.disabled = false; });
  });
})();
