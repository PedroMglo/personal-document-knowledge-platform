"use strict";
const diagram = document.getElementById("diagram");
const slider = document.getElementById("zoom");
const scale = document.getElementById("scale");
const viewport = document.getElementById("viewport");
let naturalWidth = 1800;
function resize() {
  diagram.style.width = `${naturalWidth * Number(slider.value) / 100}px`;
  scale.value = `${slider.value}%`;
}
diagram.addEventListener("load", () => { naturalWidth = diagram.naturalWidth || 1800; resize(); });
slider.addEventListener("input", resize);
document.getElementById("fit").addEventListener("click", () => {
  slider.value = Math.max(25, Math.min(200, Math.floor((viewport.clientWidth - 36) * 100 / naturalWidth / 5) * 5));
  resize();
});
resize();
