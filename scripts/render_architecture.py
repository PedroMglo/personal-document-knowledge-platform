"""Render a public architecture model as standalone SVG and PNG, fully offline."""

import hashlib
import json
import math
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

ROOT = Path(__file__).resolve().parents[1]
NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)


def main():
    source = ROOT / "docs/architecture/layout.json"
    model = json.loads(source.read_text())
    layout_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    width, height = model["width"], model["height"]
    svg = ET.Element(
        f"{{{NS}}}svg",
        {
            "width": str(width),
            "height": str(height),
            "viewBox": f"0 0 {width} {height}",
            "role": "img",
            "aria-labelledby": "title description",
            "data-layout-sha256": layout_digest,
        },
    )
    ET.SubElement(svg, f"{{{NS}}}title", {"id": "title"}).text = model["title"]
    ET.SubElement(
        svg, f"{{{NS}}}desc", {"id": "description"}
    ).text = "Arquivo Paperless único, controlo Knowledge, PIF externo, IA local, bases independentes, consulta autorizada e recuperação."
    raster = Image.new("RGB", (width, height), "#f3f6fa")
    draw = ImageDraw.Draw(raster)

    font_paths = {}
    if shutil.which("fc-match"):
        for bold in [False, True]:
            match = subprocess.run(
                ["fc-match", "-f", "%{file}", "sans:style=" + ("Bold" if bold else "Regular")],
                capture_output=True,
                text=True,
                check=True,
            )
            font_paths[bold] = match.stdout.strip()

    @lru_cache(maxsize=32)
    def font(size, bold=False):
        if font_paths.get(bold):
            return ImageFont.truetype(font_paths[bold], size)
        return ImageFont.load_default(size=size)

    def rect(x, y, w, h, fill, stroke=None, radius=16):
        ET.SubElement(
            svg,
            f"{{{NS}}}rect",
            {
                "x": str(x),
                "y": str(y),
                "width": str(w),
                "height": str(h),
                "rx": str(radius),
                "fill": fill,
                "stroke": stroke or fill,
                "stroke-width": "1.5",
            },
        )
        draw.rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=fill, outline=stroke, width=2)

    def text(x, y, value, size=18, color="#14243b", bold=False):
        element = ET.SubElement(
            svg,
            f"{{{NS}}}text",
            {
                "x": str(x),
                "y": str(y + size),
                "fill": color,
                "font-family": "sans-serif",
                "font-size": str(size),
                "font-weight": "700" if bold else "400",
            },
        )
        element.text = value
        draw.text((x, y), value, font=font(size, bold), fill=color)

    def paragraph(x, y, value, maximum_width, size=18, color="#334155", bold=False):
        words = value.split()
        line = ""
        for word in words:
            candidate = (line + " " + word).strip()
            if line and draw.textlength(candidate, font=font(size, bold)) > maximum_width:
                text(x, y, line, size, color, bold)
                y += size + 8
                line = word
            else:
                line = candidate
        if line:
            text(x, y, line, size, color, bold)
            y += size + 8
        return y

    def arrow(points, color, weight=3):
        points = [tuple(p) for p in points]
        ET.SubElement(
            svg,
            f"{{{NS}}}polyline",
            {
                "points": " ".join(f"{x},{y}" for x, y in points),
                "fill": "none",
                "stroke": color,
                "stroke-width": str(weight),
                "stroke-linejoin": "round",
            },
        )
        draw.line(points, fill=color, width=weight, joint="curve")
        x, y = points[-1]
        previous_x, previous_y = points[-2]
        theta = math.atan2(y - previous_y, x - previous_x)
        triangle = [
            (x, y),
            (x - 12 * math.cos(theta - 0.45), y - 12 * math.sin(theta - 0.45)),
            (x - 12 * math.cos(theta + 0.45), y - 12 * math.sin(theta + 0.45)),
        ]
        ET.SubElement(
            svg, f"{{{NS}}}polygon", {"points": " ".join(f"{a},{b}" for a, b in triangle), "fill": color}
        )
        draw.polygon(triangle, fill=color)

    rect(0, 0, width, height, "#f3f6fa", radius=0)
    text(40, 36, model["title"], 34, bold=True)
    text(40, 88, model["subtitle"], 21, "#415b7c")
    rect(40, 137, width - 76, 44, "#fff8e5", "#e7ca86", 9)
    text(55, 148, model["status"], 16, "#72541c")

    for card in model["cards"]:
        x, y, w, h = [card[key] for key in ["x", "y", "w", "h"]]
        rect(x, y, w, h, "#ffffff", "#ccd7e3")
        rect(x, y, 7, h, card["color"], radius=0)
        cursor = y + 18
        if card.get("kicker"):
            text(x + 24, cursor, card["kicker"], 14, card["color"], True)
            cursor += 29
        cursor = paragraph(x + 24, cursor, card["title"], w - 48, 23, bold=True) + 8
        for body in card.get("body", []):
            cursor = paragraph(x + 24, cursor, body, w - 48, 17) + 6
        if card.get("children"):
            for child in card["children"]:
                cx, cy = x + child["x"], y + child["y"]
                rect(cx, cy, child["w"], child["h"], "#f3f6fa", radius=9)
                text(cx + 13, cy + 10, child["title"], 18, bold=True)
                row = cy + 39
                for body in child["body"]:
                    row = paragraph(cx + 13, row, body, child["w"] - 26, 16) + 3
                assert row <= cy + child["h"] + 7, "Child text overflows"
        if card.get("steps"):
            step_width = 316
            for index, step in enumerate(card["steps"]):
                sx, sy = x + 22 + index * 340, y + 104
                rect(sx, sy, step_width, 166, "#f0f8f4", "#c3dfcf", 9)
                text(sx + 13, sy + 12, f"{index + 1}. " + step["title"], 19, "#176547", True)
                row = sy + 46
                for body in step["body"]:
                    row = paragraph(sx + 13, row, body, step_width - 26, 16) + 3
                assert row <= sy + 170, "Step text overflows"
                if index < 4:
                    arrow([(sx + step_width, sy + 82), (sx + 338, sy + 82)], "#17805d", 2)
        if card.get("footer"):
            paragraph(x + 23, y + h - 43, card["footer"], w - 46, 14, "#526579")
        assert not card.get("body") or cursor <= y + h - 5, f"Card text overflows: {card['title']}"

    for edge in model["edges"]:
        arrow(edge["points"], edge["color"])
        if edge.get("label"):
            x, y = edge["label_at"]
            text(x, y, edge["label"], 14, edge["color"])
    destination = source.parent / "assets"
    destination.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(svg).write(destination / "platform.svg", encoding="utf-8", xml_declaration=True)
    metadata = PngInfo()
    metadata.add_text("layout_sha256", layout_digest)
    raster.save(destination / "platform.png", optimize=True, pnginfo=metadata)
    print("SVG/PNG atualizados a partir de docs/architecture/layout.json, sem rede ou inferência.")


if __name__ == "__main__":
    main()
