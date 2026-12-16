// review.js - small helpers for the review screen.
//  1. Clicking a source ID chip shows the original record and highlights its row.
//  2. Choosing a section in "Edit a section" fills the text box with its current text.

(function () {
  var records = JSON.parse(document.getElementById("records-data").textContent);
  var sections = JSON.parse(document.getElementById("sections-data").textContent);
  var detail = document.getElementById("record-detail");

  // 1. Source ID chips
  document.querySelectorAll(".chip").forEach(function (chip) {
    chip.addEventListener("click", function () {
      var id = chip.dataset.id;
      var record = records[id];
      document.querySelectorAll("tr.highlight").forEach(function (row) { row.classList.remove("highlight"); });

      if (!record) {
        detail.textContent = id + ": this ID is not part of this alert's data.";
        detail.classList.add("not-found");
        return;
      }
      detail.classList.remove("not-found");
      // Show every field of the original record, one per line.
      detail.textContent = id + "\n" + Object.keys(record).map(function (key) {
        return "  " + key + ": " + record[key];
      }).join("\n");

      var row = document.querySelector('tr[data-record-id="' + id + '"]');
      if (row) {
        row.classList.add("highlight");
        row.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      detail.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  });

  // 2. Section editor
  var select = document.getElementById("section-select");
  var textBox = document.getElementById("section-text");
  if (select && textBox) {
    select.addEventListener("change", function () {
      textBox.value = sections[select.value] ? sections[select.value].text : "";
    });
  }
})();
