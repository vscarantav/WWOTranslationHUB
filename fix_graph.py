"""Render TRANSLATION_HUB_FLOWS.md into the offline HTML viewer with Mermaid.js.

Run python fix_graph.py [--mermaid-js path/to/mermaid.min.js].
Requires Playwright with Chromium. Only rebuilding needs the Mermaid bundle.
"""

import argparse
import hashlib
import html
import re
import tempfile
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "TRANSLATION_HUB_FLOWS.md"
OUTPUT = ROOT / "TranslationHUB_Flow_Final.html"
BUNDLE_URL = "https://cdn.jsdelivr.net/npm/mermaid@10.9.3/dist/mermaid.min.js"
BUNDLE_HASH = "5a8ec91820bd55afef049068489369910e5d6ce70c8103952f27e29d3e76e8bc"

STYLE = """
* { box-sizing: border-box; }
:root { color-scheme: light; font: 16px/1.5 Inter, system-ui, sans-serif; color: #172e3a; }
body { margin: 0; background: #f6f8f7; }
header { background: #153b40; color: white; padding: 1.2rem clamp(1rem,4vw,4rem); }
h1 { font-size: 1.25rem; margin: 0; letter-spacing: -.02em; }
h1 a { color: inherit; text-decoration: none; }
h1 a:hover { text-decoration: underline; }
.layout { display: grid; grid-template-columns: 14rem minmax(0,1fr); gap: clamp(1rem,4vw,4rem);
          max-width: 90rem; margin: auto; padding: 2.5rem clamp(1rem,4vw,4rem); }
nav { align-self: start; position: sticky; top: 1rem; display: grid; gap: .22rem; }
nav a { padding: .42rem .75rem; text-decoration: none; border-left: 3px solid transparent; }
a { color: #0c655f; }
nav a[aria-current] { background: #dfeee7; border-color: #267465; font-weight: 650; }
nav a:hover { background: #e8efec; }
h2 { margin: 0; font-size: clamp(1.7rem,3vw,2.6rem); line-height: 1.15; letter-spacing: -.04em; }
p { max-width: 78ch; }
.section-links { display: flex; flex-wrap: wrap; gap: .3rem 1.2rem; padding: 0; list-style: none; }
section { margin-top: 2.5rem; }
figure { margin: 1rem 0; border: 1px solid #c9d9d5; border-radius: .65rem; background: white; }
figcaption { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between;
             padding: .5rem 1rem; border-bottom: 1px solid #dae5e1; color: #465e65; font-size: .86rem; }
.controls { display: flex; align-items: center; gap: .35rem; }
.controls[hidden] { display: none; }
button { font: inherit; font-weight: 600; cursor: pointer; color: #174940; background: white;
         border: 1px solid #c1d4cd; border-radius: .3rem; min-width: 2.3rem; padding: .22rem .45rem; }
button:disabled { opacity: .45; cursor: default; }
.viewport { overflow: auto; padding: 1rem; }
.viewport svg { display: block; margin: auto; height: auto; width: var(--graph-width); max-width: 100%; }
.viewport.zoomed svg { max-width: none; }
article[hidden] { display: none; }
code { overflow-wrap: anywhere; }
:focus-visible { outline: 3px solid #116ca1; outline-offset: 2px; }
@media (max-width: 780px) {
  .layout { display: block; padding-top: 1rem; }
  nav { position: static; display: flex; flex-wrap: wrap; gap: .2rem; margin-bottom: 1.5rem; }
  nav a { font-size: .88rem; padding: .25rem .5rem; }
  .viewport:not(.fitted):not(.zoomed) svg { min-width: min(var(--graph-width), 36rem); }
}
@media print {
  header, nav, .controls, .section-links { display: none; }
  .layout { display: block; padding: 0; }
  article, article[hidden] { display: block; break-before: page; }
  .viewport, .viewport.zoomed { overflow: visible; }
  .viewport svg, .viewport.zoomed svg { max-height: 70vh; max-width: 100%; }
}
"""

SCRIPT = """
const articles = Array.from(document.querySelectorAll('article'));
const links = Array.from(document.querySelectorAll('nav a'));
function showSection() {
  const target = document.getElementById(location.hash.slice(1));
  const current = target?.closest('article') || articles[0];
  for (const article of articles) article.hidden = article !== current;
  for (const link of links) {
    if (link.hash === '#' + current.id) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  document.title = current.querySelector('h2').textContent + ' | TranslationHUB process map';
  if (target && target !== current) target.scrollIntoView();
  else window.scrollTo(0, 0);
}
window.addEventListener('hashchange', showSection);
showSection();
for (const figure of document.querySelectorAll('figure')) {
  const viewport = figure.querySelector('.viewport');
  const svg = viewport.querySelector('svg');
  const controls = figure.querySelector('.controls');
  controls.hidden = false;
  const fitWidth = () => Math.min(svg.viewBox.baseVal.width, viewport.clientWidth -
    parseFloat(getComputedStyle(viewport).paddingLeft) - parseFloat(getComputedStyle(viewport).paddingRight));
  controls.addEventListener('click', event => {
    const action = event.target.dataset.action;
    if (!action) return;
    if (action === 'fit') {
      viewport.classList.remove('zoomed');
      viewport.classList.add('fitted');
      svg.style.removeProperty('width');
    } else {
      const factor = action === 'in' ? 1.3 : 1 / 1.3;
      const width = Math.min(Math.max(fitWidth() * .5, svg.getBoundingClientRect().width * factor),
                             Math.max(fitWidth() * 4, svg.viewBox.baseVal.width * 2));
      viewport.classList.add('zoomed');
      svg.style.width = width + 'px';
    }
  });
}
"""


def format_prose(paragraph):
    escaped = html.escape(paragraph.strip()).replace("\n", " ")
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    return re.sub(r"\[([^\]]+)\]\(((?:\./|#)[^)]+)\)", r'<a href="\2">\1</a>', escaped)


def section_id(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def render_diagram(page, slug, title, body):
    before, diagram, after = re.split(r"^```mermaid\n(.*?)^```$", body, flags=re.M | re.S)
    # Endpoint and decision shapes carry the same meaning without color.
    for shape, name, style in [
        (r'(\w+)\(\["', "outcome", "fill:#173f43,color:#fff,stroke:#173f43"),
        (r'(\w+)\{"', "choice", "fill:#fff4dc,color:#4a3411,stroke:#ad8543"),
    ]:
        nodes = re.findall(shape, diagram)
        if nodes:
            diagram += f"\nclassDef {name} {style}\nclass {','.join(nodes)} {name}\n"
    svg = page.evaluate("""async ([id, source]) => {
      const result = await mermaid.render('map-' + id, source);
      return result.svg;
    }""", [slug, diagram])
    width = re.search(r'viewBox="[^"]*? ([\d.]+) [\d.]+"', svg)[1]
    # Give each embedded diagram a descriptive name for assistive technology.
    svg = svg.replace("<svg ", f'<svg aria-label="{html.escape(title)} flowchart" ', 1)
    notes = "".join(f"<p>{format_prose(p)}</p>" for p in after.strip().split("\n\n") if p)
    figure = f"""<figure><figcaption><span>Process flow</span>
<span class="controls" hidden><button data-action="out" aria-label="Zoom out">−</button>
<button data-action="in" aria-label="Zoom in">+</button><button data-action="fit">Fit</button></span>
</figcaption><div class="viewport" tabindex="0" aria-label="Scrollable flowchart"
style="--graph-width:{width}px">{svg}</div></figure>{notes}"""
    return f'<p>{format_prose(before)}</p>', figure


def render(bundle):
    if hashlib.sha256(bundle.read_bytes()).hexdigest() != BUNDLE_HASH:
        raise ValueError("Expected the pinned Mermaid 10.9.3 distribution.")
    sections = re.split(r"^## (.+)$", SOURCE.read_text(encoding="utf-8"), flags=re.M)
    nav = []
    articles = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content('<html lang="en"><body></body></html>')
        page.add_script_tag(path=str(bundle))
        page.evaluate("""mermaid.initialize({
          startOnLoad: false, theme: 'base', securityLevel: 'strict',
          deterministicIds: true, deterministicIDSeed: 'TranslationHUB',
          flowchart: { htmlLabels: false, useMaxWidth: false, curve: 'linear', nodeSpacing: 26, rankSpacing: 32 },
          themeVariables: { fontFamily: 'Arial, sans-serif', fontSize: '15px', primaryColor: '#e6f2ef',
            primaryTextColor: '#173537', primaryBorderColor: '#548579', lineColor: '#576f76',
            edgeLabelBackground: '#ffffff' }
        })""")
        for index in range(1, len(sections), 2):
            title, body = sections[index:index + 2]
            slug = section_id(title)
            subsections = re.split(r"^### (.+)$", body, flags=re.M)
            intro, main_figure = render_diagram(page, slug, title, subsections[0])
            detail_links = []
            details = []
            for sub_index in range(1, len(subsections), 2):
                heading, content = subsections[sub_index:sub_index + 2]
                anchor = section_id(heading)
                detail_intro, detail_figure = render_diagram(page, anchor, heading, content)
                label = html.escape(heading)
                detail_links.append(f'<li><a href="#{anchor}">{label}</a></li>')
                details.append(f'<section id="{anchor}"><h3>{label}</h3>{detail_intro}{detail_figure}</section>')
            jumps = f'<ul class="section-links">{"".join(detail_links)}</ul>' if detail_links else ''
            if slug != "hub-overview":
                nav.append(f'<a href="#{slug}">{html.escape(title)}</a>')
            articles.append(f'<article id="{slug}"><h2>{html.escape(title)}</h2>{intro}{jumps}'
                            f'{main_figure}{"".join(details)}</article>')
        browser.close()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>TranslationHUB process map</title><style>{STYLE}</style></head>
<body><header><h1><a href="#hub-overview" aria-label="TranslationHUB process map overview">TranslationHUB process map</a></h1></header><div class="layout">
<nav aria-label="Workflows">{''.join(nav)}</nav>
<main>{''.join(articles)}</main></div><script>{SCRIPT}</script></body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mermaid-js", type=Path, help="Use a local Mermaid 10.9.3 bundle")
    args = parser.parse_args()
    if args.mermaid_js:
        document = render(args.mermaid_js)
    else:
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "mermaid.min.js"
            urllib.request.urlretrieve(BUNDLE_URL, bundle)
            document = render(bundle)
    OUTPUT.write_text(document, encoding="utf-8")
    print(f"Rendered {OUTPUT.name}")


if __name__ == "__main__":
    main()
