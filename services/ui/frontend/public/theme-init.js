// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

// Pick the theme before React mounts, so the page never shows a light
// flash before switching to dark.
(function () {
  try {
    var saved = localStorage.getItem("cofolding-theme");
    var dark = saved
      ? saved === "dark"
      : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.classList.toggle("dark", dark);
  } catch (e) {
    /* private mode: fall back to the light default */
  }
})();
