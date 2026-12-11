"use strict";

function adrFieldText(column, value = "") {
  if (column === "6") return value.trim().replace(/,?\s+(?=\d)/g, ", ");
  if (["8", "9a", "9b"].includes(column)) {
    return value.trim().replace(/,?\s+(?=[A-Z]+\d)/g, ", ");
  }
  return value;
}

function adrNoteText(note = "") {
  return (note || "").replace("Kontrollér de særlige dokumentkrav til klasse 1 i ADR 5.4.1.2.1.", "").trim();
}
