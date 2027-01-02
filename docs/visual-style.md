# Drawing Shohin

Start with the question a reader should be able to answer from the picture. Put the overview in the README and the detail beside the explanation. Link to the same drawing when a second page needs it.

| Reader’s question | Drawing | Example |
| --- | --- | --- |
| What connects to what? | Outline the surrounding hardware. Give the part under discussion the most detail. | [Carrier and die](diagrams/carrier-and-die.webp) |
| Which way does data travel? | Put the host on the left. Label direction and units next to each path. | [System](diagrams/architecture.svg) |
| Where is it on the chip? | Use the actual layout. End leaders on the relevant region. | [SRAM banks](diagrams/memory.webp) |
| What works in parallel? | Separate the layers in a cutaway. Keep corresponding columns aligned. | [Paired rows](diagrams/paired-rows.svg) |
| How do the numbers compare? | Use flat marks, a common scale and direct labels. State the workload and measurement method. | [Projection times](../research/speech/README.md) |

## Lettering and color

- **Signal paths and physical views** use deep blue `#0c1b23`, pale ink `#f9f4e5` and quiet labels `#b4c9cc`. Gold `#ffc277` carries inputs, teal `#70d6be` carries results. On the die, teal identifies SRAM. A plain leader points to a part. An arrow means movement.
- **Cutaways** use blue paper `#e6eeee`, ink `#112f39` and fine construction lines. Show the relationship between parts. Say when the separation is illustrative.
- **Charts and arithmetic** use warm paper `#fbf7e9`, ink `#202820` and vermilion `#b1381c` for emphasis. Pair color with position, text or shape. Keep exact values in the accompanying text or table.
- Use Helvetica Neue or Arial for labels, Menlo or Consolas for numbers and Georgia sparingly for headings. On a 1080-unit canvas, start with 22-unit labels. Keep essential details readable in the full-size drawing and its alt text.

## Before publishing

Use a self-contained SVG with a viewBox, title and description for line art. Use WebP for dense CAD renders. Put the figure in the nearest `diagrams/` directory. Check it as an image at desktop and phone widths, with motion off, then run `make check-docs`.

For the [worked tile](architecture.md), use `python3 -m examples.matmul` to check the numbers. The [guide data](viz/data.js) gives the SRAM positions in micrometers from the bottom left. Use `y = die height − macro y − macro height` for a top-left image origin.

Reproducing the [die view](diagrams/shohin.webp) requires the [private layout archive](../releases/gf180mcu/README.md#manufacturing-input). Install the Python package `klayout` and the `cwebp` command, then run `python3 docs/viz/render_die.py /path/to/chip_top.gds.gz`. The renderer checks the [release hash](../releases/gf180mcu/manifest.json) before drawing selected layers.
