"use strict";

const $ = (id) => document.getElementById(id);

/** Nazwa na listę w Ustawieniach. iPad przedstawia się jak Mac, ale ma ekran dotykowy. */
function deviceName() {
  const about = navigator.userAgent;
  if (/iPhone/.test(about)) return "iPhone";
  if (/iPad/.test(about) || (/Macintosh/.test(about) && navigator.maxTouchPoints > 1)) return "iPad";
  if (/Android/.test(about)) return "Telefon z Androidem";
  if (/Macintosh/.test(about)) return "Mac";
  if (/Windows/.test(about)) return "Komputer z Windows";
  return "Urządzenie";
}

$("pair").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter || $("pair").querySelector("button");
  button.disabled = true;
  $("note").textContent = "";
  try {
    const response = await fetch("/api/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: $("code").value, name: deviceName() }) });
    if (response.ok) return location.replace("/");
    $("note").textContent = (await response.json()).error;
  } catch {
    $("note").textContent = "Mac nie odpowiada. Sprawdź, czy program jest włączony.";
  }
  button.disabled = false;
  $("code").select();
});
