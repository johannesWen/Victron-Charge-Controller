"""Run with the docs virtualenv: python dev/prototype_doc_palettes.py.

Compare three dark palettes on the built installation page via ?variant=A/B/C.
The generated HTML is a standalone color study; navigation opens the live docs.
"""
from pathlib import Path
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
zensical = Path(sys.executable).with_name("zensical")
subprocess.run([zensical, "build", "--clean", "--strict"], cwd=root, check=True)
page = root / "site/getting-started/installation/index.html"
html = page.read_text()
# Keep the real article, navigation and theme CSS. Only the palette demo runs.
html = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S)
for href in re.findall(r'<link rel="stylesheet" href="([^"]+)">', html):
    if href.startswith("../"):
        css = (page.parent / href).read_text()
        html = html.replace(f'<link rel="stylesheet" href="{href}">', f"<style>{css}</style>")
html = html.replace("<head>", '<head><base href="https://johanneswen.github.io/Victron-Charge-Controller/getting-started/installation/">')
controls = """
<style>
.md-header__option,.md-search,.md-header__button[for="__search"] {display:none}
body {padding-bottom:6rem}
#chooser {position:fixed;bottom:1rem;left:50%;transform:translateX(-50%);z-index:10;
display:flex;align-items:center;gap:.8rem;background:#15191f;color:#fff;border:1px solid #87909a;
border-radius:.7rem;padding:.45rem;font:15px/1.45 system-ui;text-align:center;max-width:95vw}
#chooser button {color:white;background:#38414d;cursor:pointer;border-radius:.35rem;padding:.6rem}
#chooser small {display:block;white-space:nowrap}
#chooser i {display:inline-block;width:.7rem;height:.7rem;border-radius:50%;margin-right:.25rem}
</style>
<nav id="chooser" aria-label="Prototype palette">
<button aria-label="Previous palette">←</button><output aria-live="polite"></output><button aria-label="Next palette">→</button>
</nav>
<script>
const palettes = [
  ["A", "GX Blue", "light-blue", "orange"],
  ["B", "Solar Amber", "amber", "deep-orange"],
  ["C", "Tidal Teal", "teal", "cyan"],
];
const chooser = document.querySelector("#chooser");
const url = new URL(location.href);
let index = Math.max(0, palettes.findIndex(p => p[0] === url.searchParams.get("variant")));
function render() {
  const [key, name, primary, accent] = palettes[index];
  document.body.dataset.mdColorPrimary = primary;
  document.body.dataset.mdColorAccent = accent;
  chooser.querySelector("output").innerHTML = key + " · " + name +
    '<small>slate · <i style="background:var(--md-typeset-a-color)"></i>' + primary +
    ' · <i style="background:var(--md-accent-fg-color)"></i>' + accent + '</small>';
}
function cycle(step) {
  index = (index + step + palettes.length) % palettes.length;
  render();
  url.searchParams.set("variant", palettes[index][0]);
  try { history.replaceState(null, "", url); } catch { /* Local file previews can restrict URL changes. */ }
}
chooser.firstElementChild.onclick = () => cycle(-1);
chooser.lastElementChild.onclick = () => cycle(1);
document.addEventListener("keydown", e => {
  if (e.target.isContentEditable || e.target.matches("input,textarea,select")) return;
  if (["ArrowLeft","ArrowRight"].includes(e.key)) { e.preventDefault(); cycle(e.key === "ArrowRight" ? 1 : -1); }
});
render();
</script>
"""
output = root / "site/prototype-dark-palettes.html"
output.write_text(html.replace("</body>", controls + "</body>"))
print(output)
