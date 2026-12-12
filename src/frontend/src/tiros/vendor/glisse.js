
/* Glisse core (refraction, rim light, press feedback, springs), ported to plain DOM for Tiros.
   Source: https://github.com/0kzh/glisse — src/internal/{lens,optics,drawn,refraction,press,spring,svg,layout,hold}.ts
   MIT License, Copyright (c) 2026 Kelvin Zhang. React hooks run through a small mount-once shim (react.ts). */
/* eslint-disable */
// @ts-nocheck
/* ES module wrapper for the Tiros app: the source is unchanged; it returns the API instead of setting window.Glisse. */
import * as SpringModule from "./glisse-spring.js"
/* the spring module lives in glisse-spring.js (shared with the app's motion, loaded without the rest) */
const Glisse=(function(){var defs={},cache={};
function req(from,name){var id=name;if(name==='react')id='./react';else if(name.startsWith('.')){var base=from.split('/').slice(0,-1).join('/');var parts=(base+'/'+name).split('/'),st=[];parts.forEach(function(p){if(p==='.'||p==='')return;if(p==='..')st.pop();else st.push(p)});id='./'+st.join('/')}
if(cache[id])return cache[id].exports;var m={exports:{}};cache[id]=m;defs[id](m,m.exports,function(n){return req(id,n)});return m.exports}
defs["./entry"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.stretches = exports.prefersReducedMotion = exports.createSpring = void 0;
exports.glass = glass;
exports.press = press;
const react_1 = require("./react");
const refraction_1 = require("./internal/refraction");
const press_1 = require("./internal/press");
Object.defineProperty(exports, "stretches", { enumerable: true, get: function () { return press_1.stretches; } });
const spring_1 = require("./internal/spring");
Object.defineProperty(exports, "createSpring", { enumerable: true, get: function () { return spring_1.createSpring; } });
Object.defineProperty(exports, "prefersReducedMotion", { enumerable: true, get: function () { return spring_1.prefersReducedMotion; } });
/** Makes an element Glisse glass: refraction, rim light, and (interactive) press stretch. Returns an unmount. */
function glass(el, opts = {}) {
    el.classList.add("lg-glass");
    if (opts.interactive)
        el.setAttribute("data-interactive", "");
    return (0, react_1.mountHooks)(() => { const ref = { current: el }; (0, press_1.usePress)(ref, !!opts.interactive); (0, refraction_1.useRefraction)(ref, !!opts.selection); });
}
/** Press feedback only (glass that is made glass elsewhere). */
function press(el) { return (0, react_1.mountHooks)(() => (0, press_1.usePress)({ current: el }, true)); }

};
defs["./internal/cx"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.cx = cx;
function cx(...names) {
    return names.filter(Boolean).join(" ");
}

};
defs["./internal/drawn"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.drawsLens = void 0;
exports.createDrawnLens = createDrawnLens;
const lens_1 = require("./lens");
const optics_1 = require("./optics");
// WebKit (Safari, and every browser on iOS) can't filter a backdrop with a
// lens, and bends content with one slowly: it displaces on the CPU, about
// 20ms for each of a lens's six passes over a lens 420 by 235 at 2x, however
// small the filter's other steps. So there, glass over marked content draws
// its bent rim itself. The content is painted on a canvas and made a
// texture, and each frame the glass has moved over it, a shader bends the
// part under the glass through the lens's own pull (see lens.ts), frosts and
// tints it as the glass's CSS does, and lays it over the glass's rim, fading
// out where the bend does. The middle of the glass stays the page itself,
// behind the glass's own frost.
//
// Content that fits a texture is painted whole, once, and again only when it
// changes; moving it under the glass, as scrolling it does, or the glass over
// it, paints nothing. Painting a canvas and uploading it is most of what this
// costs in Safari, which reads an accelerated canvas back from the GPU to do
// it, so that's done once however many lenses are over the content and
// however they move. Larger content, or content that changes every frame (a
// video or a canvas), is painted only under each glass, each frame it moves.
//
// What's painted is what a canvas can draw: images, video, other canvases,
// text, background colours, linear gradients and background images. Anything
// else under the rim (borders, shadows, SVG, other gradients, images from
// another origin that don't allow it) is left as the page shows it, unbent.
// After the paint, each lens costs its own size alone: four small draws on
// the GPU, and a copy onto its canvas.
/** Whether this browser draws its lenses rather than filtering with them. */
const drawsLens = () => (0, lens_1.boxUnits)() && !!stage();
exports.drawsLens = drawsLens;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
// The shaders. The lens first bends what's under it: each colour is read
// from as far in as it bends, by the lens's pull, `field` (lensField). What
// it shows is then softened as the glass's frost softens its backdrop, by a
// Gaussian blur across and then down, and last saturated and tinted as the
// glass is, and faded out where the lens doesn't bend. Bending comes before
// the frost, as it does where the browser filters: frost that was bent with
// the content would be squeezed with it, into streaks along the rim.
//
// A step drawn into a texture is drawn the right way up for the next to read
// (`st`); the last, drawn on the canvas, is turned over (`uv`).
const VERTEX = `#version 300 es
out vec2 uv;
out vec2 st;
void main() {
  vec2 corner = vec2(gl_VertexID == 1 ? 3.0 : -1.0, gl_VertexID == 2 ? 3.0 : -1.0);
  uv = vec2(corner.x + 1.0, 1.0 - corner.y) * 0.5;
  st = (corner + 1.0) * 0.5;
  gl_Position = vec4(corner, 0.0, 1.0);
}`;
// `under` is the content, `window` across and down, painted `scale` times as
// finely as the lens is drawn, with the lens's corner at `origin` in it: all
// of the content, or just what's under the lens with a margin round it. The
// lens is `size`, and pulls from at most `reach` further in. Beyond the
// content there's nothing to show.
const BEND = `#version 300 es
precision highp float;
uniform sampler2D under;
uniform sampler2D field;
uniform vec2 size;
uniform vec2 window;
uniform vec2 origin;
uniform float scale;
uniform float reach;
uniform float split;
in vec2 st;
out vec4 colour;

vec4 at(vec2 point) {
  vec2 from = (origin + point * scale) / window;
  if (any(lessThan(from, vec2(0.0))) || any(greaterThan(from, vec2(1.0)))) return vec4(0.0);
  return texture(under, from);
}

void main() {
  vec2 point = st * size;
  vec2 pull = texture(field, st).rg * reach;
  vec4 red = at(point - pull * (1.0 + 0.2 * split));
  vec4 green = at(point - pull * (1.0 + 0.1 * split));
  vec4 blue = at(point - pull);
  colour = vec4(red.r, green.g, blue.b, (red.a + green.a + blue.a) / 3.0);
}`;
// Seventeen points out to three deviations; `stride` is one deviation.
const SOFTEN = `#version 300 es
precision highp float;
uniform sampler2D under;
uniform vec2 stride;
in vec2 st;
out vec4 colour;
void main() {
  vec4 sum = vec4(0.0);
  float total = 0.0;
  for (int i = -8; i <= 8; i++) {
    float x = float(i) * 0.375;
    float weight = exp(-0.5 * x * x);
    sum += texture(under, st + stride * x) * weight;
    total += weight;
  }
  colour = sum / total;
}`;
const FINISH = `#version 300 es
precision highp float;
uniform sampler2D under;
uniform sampler2D field;
uniform float saturation;
uniform float gain;
uniform vec4 tint;
in vec2 uv;
out vec4 colour;
void main() {
  vec4 lens = texture(field, uv);
  vec4 seen = texture(under, uv);
  seen.rgb = min(seen.rgb * gain, seen.a);
  float grey = dot(seen.rgb, vec3(0.2126, 0.7152, 0.0722));
  seen.rgb = clamp(mix(vec3(grey), seen.rgb, saturation), 0.0, seen.a);
  seen.rgb = seen.rgb * (1.0 - tint.a) + tint.rgb * tint.a * seen.a;
  colour = seen * min(lens.b, lens.a);
}`;
let shared;
// The one WebGL context every lens is drawn in, then copied from: a page may
// have more glass than a browser allows contexts.
function stage() {
    if (shared !== undefined)
        return shared;
    shared = null;
    if (typeof document === "undefined")
        return null;
    try {
        shared = build();
    }
    catch {
        // No WebGL 2 to be had: the content is filtered instead.
    }
    return shared;
}
function build() {
    const canvas = document.createElement("canvas");
    const paper = document.createElement("canvas");
    const gl = canvas.getContext?.("webgl2", { antialias: false, depth: false, stencil: false });
    const pen = paper.getContext?.("2d");
    if (!gl || !pen)
        return null;
    const step = (fragment, ...names) => {
        const program = gl.createProgram();
        for (const [type, source] of [
            [gl.VERTEX_SHADER, VERTEX],
            [gl.FRAGMENT_SHADER, fragment],
        ]) {
            const shader = gl.createShader(type);
            gl.shaderSource(shader, source);
            gl.compileShader(shader);
            gl.attachShader(program, shader);
        }
        gl.linkProgram(program);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS))
            return null;
        gl.useProgram(program);
        gl.uniform1i(gl.getUniformLocation(program, "under"), 0);
        gl.uniform1i(gl.getUniformLocation(program, "field"), 1);
        return { program, at: Object.fromEntries(names.map((name) => [name, gl.getUniformLocation(program, name)])) };
    };
    const bend = step(BEND, "size", "window", "origin", "scale", "reach", "split");
    const soften = step(SOFTEN, "stride");
    const finish = step(FINISH, "saturation", "gain", "tint");
    if (!bend || !soften || !finish)
        return null;
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    gl.enable(gl.SCISSOR_TEST);
    const under = texture(gl);
    const frame = gl.createFramebuffer();
    // A lost context comes back as a new stage, and each lens's field with it.
    canvas.addEventListener("webglcontextlost", () => {
        shared = undefined;
    });
    const largest = Number(gl.getParameter(gl.MAX_TEXTURE_SIZE)) || 4096;
    return { canvas, gl, bend, soften, finish, under, largest, drawn: new Map(), frame, paper, pen };
}
function texture(gl) {
    const made = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, made);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return made;
}
const percent = (value, fallback) => value?.endsWith("%") ? parseFloat(value) / 100 : value === "left" || value === "top" ? 0 : value === "right" || value === "bottom" ? 1 : fallback;
function rounded(pen, box, radius) {
    pen.beginPath();
    if (radius > 0 && pen.roundRect)
        pen.roundRect(box.x, box.y, box.width, box.height, Math.min(radius, box.width / 2, box.height / 2));
    else
        pen.rect(box.x, box.y, box.width, box.height);
}
// Draws media `across` by `down` into a box as object-fit or background-size
// would, clipped to the box's corners.
function place(pen, media, across, down, box, fit, position, radius) {
    if (!across || !down || !box.width || !box.height)
        return;
    let width = box.width;
    let height = box.height;
    const cover = Math.max(box.width / across, box.height / down);
    const contain = Math.min(box.width / across, box.height / down);
    const scale = fit === "cover" ? cover : fit === "contain" ? contain : fit === "scale-down" ? Math.min(1, contain) : fit === "none" ? 1 : 0;
    if (scale) {
        width = across * scale;
        height = down * scale;
    }
    const [x, y] = position.split(" ");
    pen.save();
    rounded(pen, box, radius);
    pen.clip();
    pen.drawImage(media, box.x + (box.width - width) * percent(x, 0.5), box.y + (box.height - height) * percent(y, 0.5), width, height);
    pen.restore();
}
// Splits a CSS list at its top-level commas.
function split(list) {
    const parts = [];
    let depth = 0;
    let from = 0;
    for (let i = 0; i < list.length; i++) {
        if (list[i] === "(")
            depth++;
        else if (list[i] === ")")
            depth--;
        else if (list[i] === "," && !depth) {
            parts.push(list.slice(from, i).trim());
            from = i + 1;
        }
    }
    parts.push(list.slice(from).trim());
    return parts;
}
const SIDES = { top: 0, right: 90, bottom: 180, left: 270 };
// A computed linear-gradient() for a box, or null if it's anything else.
function gradient(pen, value, box) {
    const inner = /^linear-gradient\((.*)\)$/s.exec(value)?.[1];
    if (!inner)
        return null;
    const stops = split(inner);
    let angle = 180;
    const first = stops[0];
    if (/^-?[\d.]+deg$/.test(first)) {
        angle = parseFloat(first);
        stops.shift();
    }
    else if (first.startsWith("to ")) {
        const [a, b] = first.slice(3).split(" ");
        if (b === undefined)
            angle = SIDES[a] ?? 180;
        else {
            // Towards a corner: square to the line between the two beside it.
            const across = a === "left" || b === "left" ? -1 : 1;
            const up = a === "top" || b === "top" ? 1 : -1;
            angle = (Math.atan2(across * box.height, up * box.width) * 180) / Math.PI;
        }
        stops.shift();
    }
    const radians = (angle * Math.PI) / 180;
    const dx = Math.sin(radians);
    const dy = -Math.cos(radians);
    const half = (Math.abs(box.width * dx) + Math.abs(box.height * dy)) / 2;
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 2;
    const made = pen.createLinearGradient(cx - dx * half, cy - dy * half, cx + dx * half, cy + dy * half);
    const placed = stops.map((stop) => {
        const at = /^(.*?)\s+(-?[\d.]+)(%|px)$/.exec(stop);
        return at ? { colour: at[1], at: at[3] === "%" ? parseFloat(at[2]) / 100 : parseFloat(at[2]) / (2 * half) } : { colour: stop, at: NaN };
    });
    if (placed.length < 2)
        return null;
    if (Number.isNaN(placed[0].at))
        placed[0].at = 0;
    if (Number.isNaN(placed.at(-1).at))
        placed.at(-1).at = 1;
    // Stops with no place are spread evenly between those that have one.
    for (let i = 1; i < placed.length; i++) {
        if (!Number.isNaN(placed[i].at))
            continue;
        let next = i;
        while (Number.isNaN(placed[next].at))
            next++;
        for (let k = i; k < next; k++)
            placed[k].at = placed[i - 1].at + ((placed[next].at - placed[i - 1].at) * (k - i + 1)) / (next - i + 1);
    }
    try {
        let last = 0;
        for (const stop of placed)
            made.addColorStop((last = clamp(Math.max(stop.at, last), 0, 1)), stop.colour);
    }
    catch {
        return null;
    }
    return made;
}
const images = new Map();
// A background image, loading it if it's new. `loaded` is called once it is.
function image(url, loaded) {
    let made = images.get(url);
    if (!made) {
        made = new Image();
        made.crossOrigin = "anonymous";
        made.src = url;
        images.set(url, made);
    }
    if (!made.complete)
        made.addEventListener("load", loaded, { once: true });
    return made;
}
const INKED = ["fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "opacity", "fill-opacity", "stroke-opacity"];
// An inline drawing as a picture of its own: a copy that carries the colours
// and strokes the page's styles give it, since a picture has no page.
function drawing(element, style) {
    const copy = element.cloneNode(true);
    const originals = [element, ...element.querySelectorAll("*")];
    const copies = [copy, ...copy.querySelectorAll("*")];
    originals.forEach((original, i) => {
        const look = original === element ? style : getComputedStyle(original);
        for (const name of INKED)
            copies[i].style.setProperty(name, look.getPropertyValue(name));
    });
    const box = element.getBoundingClientRect();
    copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    copy.setAttribute("width", String(box.width || 1));
    copy.setAttribute("height", String(box.height || 1));
    // Its box on the page already has its size and whatever scales it: the copy is drawn into that.
    for (const name of ["width", "height", "transform", "translate", "rotate", "scale"])
        copy.style.removeProperty(name);
    copy.style.color = style.color;
    return `data:image/svg+xml,${encodeURIComponent(new XMLSerializer().serializeToString(copy))}`;
}
const transparent = (colour) => colour === "transparent" || /,\s*0\)$|\/\s*0\)$/.test(colour);
// An element's own background and, if it's an image, video or canvas, what it shows.
function boxes(element, style, alpha, changed, pieces) {
    const radius = parseFloat(style.borderTopLeftRadius) || 0;
    const colour = style.backgroundColor;
    const layer = split(style.backgroundImage).at(-1);
    const url = /^url\(["']?(.*?)["']?\)$/.exec(layer)?.[1];
    const picture = url ? image(url, changed) : null;
    const filled = !transparent(colour);
    if (filled || layer !== "none") {
        const size = style.backgroundSize.split(",").at(-1).trim();
        const position = style.backgroundPosition.split(",").at(-1).trim();
        pieces.push({
            element,
            alpha,
            media: picture ?? undefined,
            paint(pen, box) {
                if (filled) {
                    pen.fillStyle = colour;
                    rounded(pen, box, radius);
                    pen.fill();
                }
                if (picture) {
                    if (!this.barred && picture.complete && picture.naturalWidth) {
                        const fit = size === "cover" || size === "contain" ? size : size === "auto" ? "none" : "fill";
                        place(pen, picture, picture.naturalWidth, picture.naturalHeight, box, fit, position, radius);
                    }
                    return;
                }
                const fill = gradient(pen, layer, box);
                if (!fill)
                    return;
                pen.fillStyle = fill;
                rounded(pen, box, radius);
                pen.fill();
            },
        });
    }
    const fit = style.objectFit;
    const position = style.objectPosition;
    if (element instanceof HTMLImageElement) {
        if (!element.complete)
            element.addEventListener("load", changed, { once: true });
        pieces.push({
            element,
            alpha,
            media: element,
            paint(pen, box) {
                if (!this.barred && element.complete && element.naturalWidth) {
                    place(pen, element, element.naturalWidth, element.naturalHeight, box, fit, position, radius);
                }
            },
        });
    }
    else if (element instanceof HTMLVideoElement) {
        pieces.push({
            element,
            alpha,
            media: element,
            live: () => `${element.currentTime}|${element.readyState}`,
            paint(pen, box) {
                if (!this.barred && element.readyState >= 2) {
                    place(pen, element, element.videoWidth, element.videoHeight, box, fit, position, radius);
                }
            },
        });
    }
    else if (element instanceof SVGSVGElement) {
        const picture = image(drawing(element, style), changed);
        pieces.push({
            element,
            alpha,
            paint(pen, box) {
                if (picture.complete && picture.naturalWidth)
                    pen.drawImage(picture, box.x, box.y, box.width, box.height);
            },
        });
    }
    else if (element instanceof HTMLCanvasElement) {
        let frame = 0;
        pieces.push({
            element,
            alpha,
            media: element,
            // A canvas doesn't say when it's drawn on, so it's taken to be, each frame.
            live: () => frame++,
            paint(pen, box) {
                if (!this.barred && element.width && element.height) {
                    place(pen, element, element.width, element.height, box, "fill", position, radius);
                }
            },
        });
    }
}
// A text node's words, each where the page laid it out, so that wrapped,
// centred and justified lines all come out as they are.
function words(node, style, pen, origin) {
    const found = [];
    const range = document.createRange();
    const metrics = pen.measureText("x");
    const ascent = metrics.fontBoundingBoxAscent ?? metrics.actualBoundingBoxAscent;
    const descent = metrics.fontBoundingBoxDescent ?? metrics.actualBoundingBoxDescent;
    const upper = style.textTransform === "uppercase";
    const lower = style.textTransform === "lowercase";
    let word = null;
    let right = 0;
    let top = 0;
    let at = 0;
    for (const letter of node.data) {
        range.setStart(node, at);
        range.setEnd(node, (at += letter.length));
        const box = range.getClientRects()[0];
        // Space, shown or collapsed, ends a word; so does the next line.
        if (!box || !box.width || !letter.trim()) {
            word = null;
            continue;
        }
        if (word && (Math.abs(box.top - top) > box.height / 2 || box.left < right - 1))
            word = null;
        if (!word) {
            // The text sits in the middle of its line's box.
            const baseline = box.top + (box.height - ascent - descent) / 2 + ascent;
            found.push((word = { text: "", x: box.left - origin.left, y: baseline - origin.top }));
            top = box.top;
        }
        word.text += upper ? letter.toUpperCase() : lower ? letter.toLowerCase() : letter;
        right = box.right;
    }
    return found;
}
function text(node, parent, style, alpha, pen, pieces) {
    if (!node.data.trim())
        return;
    // The text may be zoomed or scaled, which its style's sizes leave out.
    const box = parent.getBoundingClientRect();
    const grown = parent instanceof HTMLElement && parent.offsetHeight ? box.height / parent.offsetHeight : 1;
    const font = `${style.fontStyle} ${style.fontWeight} ${parseFloat(style.fontSize) * grown}px ${style.fontFamily}`;
    const spacing = style.letterSpacing === "normal" ? "0px" : `${parseFloat(style.letterSpacing) * grown}px`;
    const colour = style.webkitTextFillColor || style.color;
    pen.font = font;
    const found = words(node, style, pen, box);
    if (!found.length || transparent(colour))
        return;
    pieces.push({
        element: parent,
        alpha,
        paint(to, box) {
            to.font = font;
            to.fillStyle = colour;
            to.textBaseline = "alphabetic";
            if ("letterSpacing" in to)
                to.letterSpacing = spacing;
            for (const word of found)
                to.fillText(word.text, box.x + word.x, box.y + word.y);
            if ("letterSpacing" in to)
                to.letterSpacing = "0px";
        },
    });
}
const scenes = new Map();
function scene(source) {
    const found = scenes.get(source);
    if (found)
        return found;
    const made = {
        source,
        lenses: new Set(),
        pieces: [],
        stale: true,
        version: 0,
        measured: -1,
        from: new DOMRect(),
        boxes: [],
        key: "",
        whole: null,
        stop() { },
    };
    const mark = () => {
        made.stale = true;
    };
    const observer = new MutationObserver((records) => {
        // The lenses' own canvases aren't the content's.
        if (records.some((record) => !(record.target instanceof Element) || !record.target.closest(".lg-drawn")))
            mark();
    });
    observer.observe(source, { subtree: true, childList: true, characterData: true, attributes: true });
    const resizes = new ResizeObserver(mark);
    resizes.observe(source);
    window.addEventListener("resize", mark);
    source.addEventListener("load", mark, true);
    document.fonts?.addEventListener?.("loadingdone", mark);
    // The page's theme, which recolours the content without changing it.
    const theme = new MutationObserver(mark);
    theme.observe(document.documentElement, { attributes: true });
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    scheme.addEventListener?.("change", mark);
    made.stop = () => {
        theme.disconnect();
        scheme.removeEventListener?.("change", mark);
        observer.disconnect();
        resizes.disconnect();
        window.removeEventListener("resize", mark);
        source.removeEventListener("load", mark, true);
        document.fonts?.removeEventListener?.("loadingdone", mark);
        const { whole } = made;
        if (whole && whole.of === shared)
            whole.of.gl.deleteTexture(whole.texture);
        made.whole = null;
    };
    scenes.set(source, made);
    return made;
}
// Finds the content's pieces, in the order of the document.
function survey(made, pen) {
    made.stale = false;
    made.version++;
    const pieces = (made.pieces = []);
    const changed = () => {
        made.version++;
    };
    const visit = (element, alpha) => {
        const style = getComputedStyle(element);
        if (style.display === "none" || element.classList.contains("lg-drawn"))
            return;
        alpha *= parseFloat(style.opacity) || 0;
        if (alpha <= 0)
            return;
        const shown = style.visibility !== "hidden";
        if (shown)
            boxes(element, style, alpha, changed, pieces);
        // A drawing is painted as one picture.
        if (element instanceof SVGSVGElement)
            return;
        for (const child of element.childNodes) {
            if (child instanceof Element)
                visit(child, alpha);
            else if (shown && child instanceof Text)
                text(child, element, style, alpha, pen, pieces);
        }
    };
    visit(made.source, 1);
}
// Each piece's box now, once a frame, however many lenses ask.
function measure(made, frame, pen) {
    if (made.measured === frame)
        return;
    made.measured = frame;
    if (made.stale)
        survey(made, pen);
    const from = (made.from = made.source.getBoundingClientRect());
    let key = `${made.version}`;
    made.boxes = made.pieces.map((piece) => {
        const box = piece.element.getBoundingClientRect();
        key += `|${(box.x - from.x).toFixed(2)},${(box.y - from.y).toFixed(2)},${box.width.toFixed(2)},${box.height.toFixed(2)}`;
        if (piece.live)
            key += `,${piece.live()}`;
        return box;
    });
    made.key = key;
}
// Whether a canvas would let itself be read back after drawing this.
function readable(media) {
    const probe = document.createElement("canvas");
    probe.width = probe.height = 1;
    const pen = probe.getContext("2d");
    try {
        pen.drawImage(media, 0, 0, 1, 1);
        pen.getImageData(0, 0, 1, 1);
        return true;
    }
    catch {
        return false;
    }
}
// Paints the content on the stage's paper, `across` by `down` px, `density`
// px to the page's px, with the page's point (`left`, `top`) at its corner,
// and makes it the texture `target`. Pieces wholly outside `near` are left
// out. False if it can't be made a texture at all.
function paintInto(on, made, target, left, top, density, across, down, near) {
    const { gl, pen, paper } = on;
    const from = made.from;
    if (paper.width !== across || paper.height !== down) {
        paper.width = across;
        paper.height = down;
    }
    const paint = () => {
        pen.setTransform(1, 0, 0, 1, 0, 0);
        pen.clearRect(0, 0, across, down);
        pen.setTransform(density, 0, 0, density, -left * density, -top * density);
        pen.save();
        pen.beginPath();
        pen.rect(from.x, from.y, from.width, from.height);
        pen.clip();
        made.pieces.forEach((piece, i) => {
            const box = made.boxes[i];
            if (near && (box.right < near.left || box.left > near.right || box.bottom < near.top || box.top > near.bottom))
                return;
            pen.globalAlpha = piece.alpha;
            piece.paint(pen, box);
        });
        pen.restore();
    };
    const upload = () => {
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, target);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, paper);
    };
    paint();
    try {
        upload();
        return true;
    }
    catch {
        // Something painted is from another origin: find it, and leave it out from now on.
        for (const piece of made.pieces)
            if (piece.media && !piece.barred)
                piece.barred = !readable(piece.media);
        paper.width = across;
        paint();
        try {
            upload();
            return true;
        }
        catch {
            return false;
        }
    }
}
// The most pixels content is painted whole in: a texture of 32MB.
const WHOLE = 1 << 23;
// The content painted whole, painting it again only if it's changed, or
// null if it's to be painted under each lens instead: when it changes every
// frame, or is too large to paint at least twice as finely as the page's px,
// or as finely as the lenses are drawn if that's less.
function paintWhole(on, made, density) {
    const { width, height } = made.from;
    if (!width || !height || made.pieces.some((piece) => piece.live))
        return null;
    const finest = Math.min(density, on.largest / Math.max(width, height), Math.sqrt(WHOLE / (width * height)));
    if (finest < Math.min(density, 2))
        return null;
    const key = `${made.key}|${finest}`;
    let whole = made.whole;
    if (whole?.of === on && whole.key === key)
        return whole;
    if (whole?.of !== on)
        whole = made.whole = { texture: texture(on.gl), of: on, key: "", density: 0, across: 0, down: 0 };
    whole.key = "";
    whole.density = finest;
    whole.across = Math.ceil(width * finest);
    whole.down = Math.ceil(height * finest);
    if (!paintInto(on, made, whole.texture, made.from.x, made.from.y, finest, whole.across, whole.down, null))
        return null;
    // The texture holds it now; a paper that size would hold as much again.
    on.paper.width = on.paper.height = 0;
    whole.key = key;
    return whole;
}
const lenses = new Set();
let ticking = 0;
let frames = 0;
function tick() {
    frames++;
    for (const lens of lenses)
        lens.draw(frames);
    ticking = lenses.size ? requestAnimationFrame(tick) : 0;
}
const fields = new Map();
// A CSS colour as red, green, blue and alpha, each from 0 to 1.
function parse(pen, colour) {
    pen.fillStyle = "#0000";
    pen.fillStyle = colour;
    const value = String(pen.fillStyle);
    if (value.startsWith("#")) {
        const [r, g, b] = [1, 3, 5].map((at) => parseInt(value.slice(at, at + 2), 16) / 255);
        return [r, g, b, 1];
    }
    const [r = 0, g = 0, b = 0, a = 1] = (value.match(/[\d.]+/g) ?? []).map(Number);
    return [r / 255, g / 255, b / 255, a];
}
/**
 * Makes `glass` a lens over `content` that draws its own bent rim, in a
 * canvas kept inside it, under everything else it holds. It follows the
 * glass and the content by itself, each frame, so `update` does nothing.
 */
function createDrawnLens(glass, content, options) {
    const made = scene(content);
    const layer = document.createElement("i");
    layer.className = "lg-drawn";
    layer.setAttribute("aria-hidden", "true");
    const canvas = document.createElement("canvas");
    const to = canvas.getContext("2d");
    layer.append(canvas);
    let active = false;
    let shape = null;
    let reach = 0;
    let dispersion = 0;
    let blur = 0;
    let fieldKey = "";
    let field = null;
    let fieldOf = null;
    let last = "";
    let was = "";
    const read = () => {
        const style = getComputedStyle(glass);
        shape = (0, lens_1.shapeOf)(glass, style);
        if (!shape)
            return;
        ({ reach, dispersion } = (0, lens_1.tuning)(style, shape, options));
        const frost = parseFloat(style.getPropertyValue("--lg-blur"));
        blur = Number.isFinite(frost) ? frost : 3;
        const density = Math.min(devicePixelRatio || 1, 2);
        const key = [shape.width, shape.height, shape.radius, shape.exponent ?? 2, density, JSON.stringify(options)].join("|");
        if (key !== fieldKey)
            field = null;
        fieldKey = key;
        // Read again with nothing changed, as after each render, what's drawn still stands.
        const now = [key, reach, dispersion, blur].join("|");
        if (now === was)
            return;
        was = now;
        last = "";
    };
    // The lens's pull as a texture, drawn once for its shape.
    const pull = (on) => {
        if (field && fieldOf === on)
            return field;
        let drawn = fields.get(fieldKey);
        if (!drawn) {
            if (fields.size > 32)
                fields.clear();
            const density = Math.min(devicePixelRatio || 1, 2);
            fields.set(fieldKey, (drawn = (0, lens_1.lensField)(shape, options, density)));
        }
        const { gl } = on;
        gl.activeTexture(gl.TEXTURE1);
        field = texture(gl);
        fieldOf = on;
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, drawn.columns, drawn.rows, 0, gl.RGBA, gl.FLOAT, drawn.data);
        return field;
    };
    const drawn = {
        draw(frame) {
            const on = stage();
            if (!on || !to || !shape)
                return;
            // React may have replaced everything in the glass.
            if (layer.parentNode !== glass)
                glass.prepend(layer);
            const at = glass.getBoundingClientRect();
            if (!at.width || !at.height || at.bottom < 0 || at.right < 0 || at.top > innerHeight || at.left > innerWidth)
                return;
            measure(made, frame, on.pen);
            const density = Math.min(devicePixelRatio || 1, 3);
            // The glass may be scaled; its reach is with it. A displacement of
            // `reach` pulls from half that far (see lens.ts).
            const scale = Math.min(at.width, at.height) / Math.min(shape.width, shape.height);
            const pulled = (reach * scale) / 2;
            const frost = blur * scale;
            const margin = Math.ceil(pulled * (1 + 0.2 * dispersion)) + 1;
            const finished = getComputedStyle(glass);
            const tint = finished.backgroundColor;
            const { gain, saturation } = (0, optics_1.finishOf)(finished);
            const from = made.from;
            const key = [
                (at.x - from.x).toFixed(2),
                (at.y - from.y).toFixed(2),
                at.width.toFixed(2),
                at.height.toFixed(2),
                density,
                pulled,
                dispersion,
                frost,
                tint,
                gain,
                saturation,
                fieldKey,
                made.key,
            ].join("|");
            if (key === last)
                return;
            last = key;
            // What's under the glass, as the page lays it out: all the content,
            // painted once, or what's under the glass and a margin round it.
            const { gl, pen } = on;
            let under;
            let span;
            let origin;
            let finer = 1;
            const whole = paintWhole(on, made, density);
            if (whole) {
                under = whole.texture;
                span = [whole.across, whole.down];
                origin = [(at.x - from.x) * whole.density, (at.y - from.y) * whole.density];
                finer = whole.density / density;
            }
            else {
                const across = Math.ceil((at.width + 2 * margin) * density);
                const down = Math.ceil((at.height + 2 * margin) * density);
                const near = new DOMRect(at.x - margin, at.y - margin, at.width + 2 * margin, at.height + 2 * margin);
                if (!paintInto(on, made, on.under, near.x, near.y, density, across, down, near))
                    return;
                under = on.under;
                span = [across, down];
                origin = [margin * density, margin * density];
            }
            const width = Math.round(at.width * density);
            const height = Math.round(at.height * density);
            if (on.canvas.width < width || on.canvas.height < height) {
                on.canvas.width = Math.max(on.canvas.width, width);
                on.canvas.height = Math.max(on.canvas.height, height);
            }
            // Bent, then frosted across and down, each into a texture the lens's size.
            const sized = `${width}|${height}`;
            let steps = on.drawn.get(sized);
            if (!steps) {
                if (on.drawn.size >= 16) {
                    for (const set of on.drawn.values())
                        for (const each of set)
                            gl.deleteTexture(each);
                    on.drawn.clear();
                }
                steps = [texture(gl), texture(gl), texture(gl)];
                for (const each of steps) {
                    gl.bindTexture(gl.TEXTURE_2D, each);
                    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, width, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
                }
                on.drawn.set(sized, steps);
            }
            gl.activeTexture(gl.TEXTURE1);
            gl.bindTexture(gl.TEXTURE_2D, pull(on));
            gl.activeTexture(gl.TEXTURE0);
            gl.viewport(0, 0, width, height);
            gl.scissor(0, 0, width, height);
            gl.bindFramebuffer(gl.FRAMEBUFFER, on.frame);
            let seen = under;
            const into = (step, target) => {
                gl.useProgram(step.program);
                gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, target, 0);
                gl.bindTexture(gl.TEXTURE_2D, seen);
                seen = target;
                return step.at;
            };
            const bent = into(on.bend, steps[0]);
            gl.uniform2f(bent.size, width, height);
            gl.uniform2f(bent.window, ...span);
            gl.uniform2f(bent.origin, ...origin);
            gl.uniform1f(bent.scale, finer);
            gl.uniform1f(bent.reach, pulled * density);
            gl.uniform1f(bent.split, dispersion);
            gl.drawArrays(gl.TRIANGLES, 0, 3);
            const deviation = frost * density;
            if (deviation >= 0.2) {
                gl.uniform2f(into(on.soften, steps[1]).stride, deviation / width, 0);
                gl.drawArrays(gl.TRIANGLES, 0, 3);
                gl.uniform2f(into(on.soften, steps[2]).stride, 0, deviation / height);
                gl.drawArrays(gl.TRIANGLES, 0, 3);
            }
            gl.bindFramebuffer(gl.FRAMEBUFFER, null);
            gl.clearColor(0, 0, 0, 0);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.useProgram(on.finish.program);
            gl.bindTexture(gl.TEXTURE_2D, seen);
            gl.uniform1f(on.finish.at.saturation, saturation);
            gl.uniform1f(on.finish.at.gain, gain);
            gl.uniform4f(on.finish.at.tint, ...parse(pen, tint));
            gl.drawArrays(gl.TRIANGLES, 0, 3);
            if (canvas.width !== width || canvas.height !== height) {
                canvas.width = width;
                canvas.height = height;
            }
            else
                to.clearRect(0, 0, width, height);
            // The stage draws from its bottom left.
            to.drawImage(on.canvas, 0, on.canvas.height - height, width, height, 0, 0, width, height);
        },
    };
    const lens = {
        setActive(next) {
            if (next === active)
                return;
            active = next;
            if (active) {
                read();
                glass.prepend(layer);
                glass.setAttribute("data-drawn", "");
                made.lenses.add(drawn);
                lenses.add(drawn);
                // Drawn now, not on the next frame: glass first seen would be a frame without its bend.
                drawn.draw(frames);
                ticking || (ticking = requestAnimationFrame(tick));
            }
            else {
                layer.remove();
                glass.removeAttribute("data-drawn");
                made.lenses.delete(drawn);
                lenses.delete(drawn);
            }
        },
        update() { },
        refit() {
            if (active)
                read();
        },
        destroy() {
            lens.setActive(false);
            if (field && fieldOf && fieldOf === shared)
                fieldOf.gl.deleteTexture(field);
            field = null;
            if (made.lenses.size)
                return;
            made.stop();
            scenes.delete(content);
        },
    };
    return lens;
}

};
defs["./internal/hold"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.held = exports.HOLD = void 0;
/**
 * How long a touch rests on a control before it belongs to the control rather
 * than the page, as with UIScrollView's delay before its controls take a
 * touch. A quick swipe that starts on a control still scrolls the page; a
 * press held this long, or a drag already under way, keeps the touch.
 */
exports.HOLD = 150;
const held = (at, moved) => moved || performance.now() - at >= exports.HOLD;
exports.held = held;

};
defs["./internal/layout"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.useLayout = void 0;
const react_1 = require("../react");
/**
 * `useLayoutEffect` where there's a page to lay out. On a server there's
 * none, and React 18 warns of a layout effect there: it's a plain effect,
 * which doesn't run there either.
 */
exports.useLayout = typeof document === "undefined" ? react_1.useEffect : react_1.useLayoutEffect;

};
defs["./internal/lens"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.over = exports.unseen = exports.quiet = exports.flat = exports.REFRACTION = exports.boxUnits = void 0;
exports.edgeOf = edgeOf;
exports.distance = distance;
exports.outline = outline;
exports.depthOf = depthOf;
exports.lensMap = lensMap;
exports.lensField = lensField;
exports.shapeOf = shapeOf;
exports.tuning = tuning;
exports.whenIdle = whenIdle;
exports.onPress = onPress;
exports.whenCalm = whenCalm;
exports.whenShown = whenShown;
exports.understudy = understudy;
exports.liftAhead = liftAhead;
exports.mask = mask;
exports.createLens = createLens;
exports.createBackdropLens = createBackdropLens;
exports.fitBackdropLens = fitBackdropLens;
const spring_1 = require("./spring");
const svg_1 = require("./svg");
// Aave's light for dark and light surroundings.
const DARK = { angle: 45, glow: 0.4, spread: 0.5, glowPower: 1.5, edge: 0.5, edgeWidth: 2, edgePower: 1.5 };
const LIGHT = { angle: 30, glow: 0.4, spread: 0.5, glowPower: 2, edge: 0.5, edgeWidth: 1.5, edgePower: 1 };
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
// erf(x) ≈ tanh(√π x)
const erf = (x) => Math.tanh(1.7724538509 * x);
// CSS's corner-shape makes a box's corners squarer than round: each is a
// superellipse, x^e + y^e = r^e from the corner's centre, where a round
// corner's exponent e is 2 and a squircle's 4. There's no formula for how far
// a point is from such a curve, so it's reckoned from the curve's level,
// r - (x^e + y^e)^(1/e). That reads short by the length of its gradient
// there, 16% short across a squircle's diagonal. Divided by that length it's
// the distance at the edge, where the rim's light and line are drawn. Further
// in, the length is eased to 1, as it is at the corner's centre, where the
// level is the distance again. In a squircle of 28px or more that's within
// 0.03px of the true distance across the rim's light, and within 3% of the
// radius anywhere.
// Where a point in a corner of the given exponent stands against its curve, `x` and `y` being from the corner's centre and both over 0.
function squarer(x, y, radius, exponent, edge) {
    // As shares of the greater of the two, so that no power overflows.
    const most = Math.max(x, y);
    const across = x / most;
    const down = y / most;
    const level = most * (across ** exponent + down ** exponent) ** (1 / exponent);
    // The way the curve faces there, and the length of its level's gradient.
    const nx = across ** (exponent - 1);
    const ny = down ** (exponent - 1);
    const length = Math.hypot(nx, ny);
    const slope = length / (level / most) ** (exponent - 1);
    const depth = radius - level;
    // Outside the curve there's no centre to ease towards.
    const eased = depth > 0 ? slope + ((1 - slope) * depth) / radius : slope;
    edge.distance = -Math.min(radius, depth / eased);
    edge.x = nx / length;
    edge.y = ny / length;
}
/**
 * Where a point stands against the edge of a rounded rectangle centred on the
 * origin, whose corners are of `radius` and curve by `exponent` (see `Shape`).
 */
function edgeOf(x, y, halfWidth, halfHeight, radius, exponent, edge) {
    const qx = Math.abs(x) - halfWidth + radius;
    const qy = Math.abs(y) - halfHeight + radius;
    if (qx > 0 && qy > 0) {
        if (exponent === 2 || radius <= 0) {
            const length = Math.hypot(qx, qy);
            edge.distance = length - radius;
            edge.x = qx / length;
            edge.y = qy / length;
        }
        else
            squarer(qx, qy, radius, exponent, edge);
    }
    else if (qx > qy) {
        edge.distance = qx - radius;
        edge.x = 1;
        edge.y = 0;
    }
    else {
        edge.distance = qy - radius;
        edge.x = 0;
        edge.y = 1;
    }
}
const measured = { distance: 0, x: 0, y: 0 };
// Signed distance to a rounded rectangle centred on the origin; negative
// inside. Its corners are round, or by `exponent` squarer.
function distance(x, y, halfWidth, halfHeight, radius, exponent = 2) {
    if (exponent !== 2) {
        edgeOf(x, y, halfWidth, halfHeight, radius, exponent, measured);
        return measured.distance;
    }
    const qx = Math.abs(x) - halfWidth + radius;
    const qy = Math.abs(y) - halfHeight + radius;
    return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - radius;
}
/** A shape's edge as an SVG path, in px from its top left: for a shape whose corners no `rx` draws. */
function outline({ width, height, radius, exponent = 2 }) {
    let path = "";
    // Each corner in turn, clockwise from the top right, as 32 lines along its curve.
    const corners = [
        [width - radius, radius, 1, -1],
        [width - radius, height - radius, 1, 1],
        [radius, height - radius, -1, 1],
        [radius, radius, -1, -1],
    ];
    corners.forEach(([x, y, across, down], corner) => {
        for (let step = 0; step <= 32; step++) {
            // The curve runs from its side to its top or bottom: clockwise for two corners, and the other way for the two between.
            const angle = ((corner % 2 ? step : 32 - step) / 32) * (Math.PI / 2);
            const [u, v] = [Math.cos(angle) ** (2 / exponent), Math.sin(angle) ** (2 / exponent)];
            path += `${path ? "L" : "M"}${(x + across * radius * u).toFixed(2)} ${(y + down * radius * v).toFixed(2)}`;
        }
    });
    return `${path}Z`;
}
// The circular arc that sags by `sag` across `half`, scaled so its slope
// averages a half over that span.
function arc(sag, half) {
    const radius = (half * half + sag * sag) / (2 * sag);
    let sum = 0;
    for (let i = 0; i <= 200; i++) {
        const x = (i / 200) * half;
        const slope = x / Math.sqrt(radius * radius - x * x);
        sum += i === 0 || i === 200 ? slope / 2 : slope;
    }
    const mean = sum / 200;
    return { radius, scale: mean > 0 ? 0.5 / mean : 1 };
}
const slope = (x, { radius, scale }) => {
    const inside = Math.min(x, 0.999 * radius);
    return (inside / Math.sqrt(radius * radius - inside * inside)) * scale;
};
// How far a rounded bezel bends, from 1 at its edge to 0 where it meets the
// flat of the glass, `t` being how far in that is: a ray straight down
// through a squircle's surface, bent by glass of index 1.5, lands further in
// by the tangent of how far it turned, times the glass under it.
const BEZEL = (() => {
    const samples = new Float32Array(256);
    let most = 0;
    for (let i = 0; i < samples.length; i++) {
        const t = Math.max(0.004, i / (samples.length - 1));
        const surface = (1 - (1 - t) ** 4) ** 0.25;
        const incident = Math.atan((1 - t) ** 3 / surface ** 3);
        const refracted = Math.asin(Math.sin(incident) / 1.5);
        samples[i] = Math.tan(incident - refracted) * (0.6 + surface);
        most = Math.max(most, samples[i]);
    }
    return samples.map((sample) => sample / most);
})();
function bezel(t) {
    const at = clamp(t, 0, 1) * (BEZEL.length - 1);
    const lower = Math.floor(at);
    const a = BEZEL[lower];
    return a + (BEZEL[Math.min(lower + 1, BEZEL.length - 1)] - a) * (at - lower);
}
/** The width of the band that bends, in px. */
function depthOf({ width, height }, options) {
    const depth = options.depth * (options.relative ? Math.min(width, height) : 1);
    return options.maxDepth === undefined ? depth : Math.min(depth, options.maxDepth);
}
// A lens's pull at each point from its centre. Outside the lens, `edge` is
// all that's set.
function puller(shape, options) {
    const halfWidth = shape.width / 2;
    const halfHeight = shape.height / 2;
    const radius = clamp(shape.radius, 0, Math.min(halfWidth, halfHeight));
    const exponent = shape.exponent ?? 2;
    const depth = depthOf(shape, options);
    if (options.bezel) {
        // The way in from the rim, turned smoothly round each corner: that of a
        // rim whose corners are at least as round as the bezel is wide.
        const round = clamp(Math.max(radius, depth), 0, Math.min(halfWidth, halfHeight));
        return (x, y, pull) => {
            pull.edge = distance(x, y, halfWidth, halfHeight, radius, exponent);
            pull.x = pull.y = pull.amount = 0;
            if (pull.edge >= 0 || depth <= 0 || -pull.edge >= depth)
                return;
            const qx = Math.abs(x) - halfWidth + round;
            const qy = Math.abs(y) - halfHeight + round;
            if (qx > 0 && qy > 0) {
                // Round a squarer corner it turns as that corner's curve does, drawn
                // through the point: late, and then quickly, and as smoothly.
                const most = Math.max(qx, qy);
                const towardsX = exponent === 2 ? qx : (qx / most) ** (exponent - 1);
                const towardsY = exponent === 2 ? qy : (qy / most) ** (exponent - 1);
                const length = Math.hypot(towardsX, towardsY);
                pull.x = (Math.sign(x) * towardsX) / length;
                pull.y = (Math.sign(y) * towardsY) / length;
            }
            else if (qx > qy)
                pull.x = Math.sign(x);
            else
                pull.y = Math.sign(y);
            pull.amount = bezel(-pull.edge / depth);
        };
    }
    const dome = options.dome * (options.relative ? Math.min(shape.width, shape.height) : 1);
    const { splay } = options;
    const innerWidth = Math.max(0, halfWidth - depth);
    const innerHeight = Math.max(0, halfHeight - depth);
    const innerRadius = clamp(radius, 0, Math.min(innerWidth, innerHeight));
    const ramp = depth > 0 ? 1 / (depth * Math.SQRT2) : 1e6;
    const sag = Math.max(0.01, Math.min(dome, Math.min(halfWidth, halfHeight) - 1));
    const across = dome > 0 ? arc(sag, halfWidth) : null;
    const down = dome > 0 ? arc(sag, halfHeight) : null;
    const reach = 0.5 * Math.min(halfWidth, halfHeight);
    return (x, y, pull) => {
        pull.edge = distance(x, y, halfWidth, halfHeight, radius, exponent);
        pull.x = pull.y = pull.amount = 0;
        if (pull.edge >= 0)
            return;
        const ax = Math.abs(x);
        const ay = Math.abs(y);
        let dx = across ? Math.sign(x) * slope(ax, across) : clamp(x / halfWidth, -1, 1);
        let dy = down ? Math.sign(y) * slope(ay, down) : clamp(y / halfHeight, -1, 1);
        // Near the top and bottom the pull turns towards straight down and up,
        // near the sides towards straight across, keeping its strength.
        if (splay < 1 && reach > 0) {
            const keepX = Math.max(0, 1 - (halfHeight - ay) / reach) * (1 - splay);
            const keepY = Math.max(0, 1 - (halfWidth - ax) / reach) * (1 - splay);
            if (keepX > 0.001 || keepY > 0.001) {
                const before = Math.hypot(dx, dy);
                dx *= 1 - keepX;
                dy *= 1 - keepY;
                const after = Math.hypot(dx, dy);
                if (after > 0.001) {
                    dx *= before / after;
                    dy *= before / after;
                }
            }
        }
        pull.x = dx;
        pull.y = dy;
        pull.amount = 0.5 * (1 + erf(distance(x, y, innerWidth, innerHeight, innerRadius, exponent) * ramp));
    };
}
// Fully in once the pull reaches about a twentieth of its strength, and
// smoothed over the last pixel at the edge.
const bends = ({ edge, amount }) => Math.min(1, amount * 20, -edge);
/**
 * Draws a lens's map, after Aave's: within a band about `depth` wide around
 * the rim, each point shows content from further in, by the slope of a
 * shallow dome there (or as a bezel bends, see `LensOptions.bezel`), and the
 * rest is left as it is. The light is a glow along the light's axis and a
 * thin lit edge. Its alpha fades out where the bend does, so the middle
 * shows the content exactly: a displacement map can't hold "none" exactly in
 * a byte, and WebKit, which stretches the map across a long box, would
 * otherwise shift the middle by a pixel.
 */
function lensMap(shape, options, light, density) {
    const { width, height } = shape;
    const halfWidth = width / 2;
    const halfHeight = height / 2;
    const columns = Math.max(1, Math.round(width * density));
    const rows = Math.max(1, Math.round(height * density));
    const pullAcross = new Uint8ClampedArray(columns * rows * 4);
    const pullDown = new Uint8ClampedArray(columns * rows * 4);
    const caught = new Uint8ClampedArray(columns * rows * 4);
    const shapeMask = new Uint8ClampedArray(columns * rows * 4);
    const grey = (data, i, value, alpha = 255) => {
        data[i] = data[i + 1] = data[i + 2] = value;
        data[i + 3] = alpha;
    };
    const pullAt = puller(shape, options);
    const pull = { edge: 0, x: 0, y: 0, amount: 0 };
    const cos = Math.cos((light.angle * Math.PI) / 180);
    const sin = Math.sin((light.angle * Math.PI) / 180);
    const glowStart = (1 - light.spread) * Math.SQRT2;
    const glowRange = light.spread * Math.SQRT2;
    for (let row = 0; row < rows; row++) {
        for (let column = 0; column < columns; column++) {
            const i = (row * columns + column) * 4;
            const x = ((column + 0.5) / columns) * width - halfWidth;
            const y = ((row + 0.5) / rows) * height - halfHeight;
            pullAt(x, y, pull);
            const { edge, amount: falloff } = pull;
            // Smoothed over the last pixel at the edge.
            const inside = Math.round(255 * clamp(-edge, 0, 1));
            if (edge >= 0) {
                grey(shapeMask, i, 0, inside);
                grey(pullAcross, i, 128);
                grey(pullDown, i, 128);
                grey(caught, i, 128, 0);
                continue;
            }
            grey(shapeMask, i, Math.round(255 * falloff), inside);
            grey(pullAcross, i, Math.round((0.5 - 0.5 * pull.x * falloff) * 255));
            grey(pullDown, i, Math.round((0.5 - 0.5 * pull.y * falloff) * 255));
            const facing = Math.abs(clamp(x / halfWidth, -1, 1) * cos + clamp(y / halfHeight, -1, 1) * sin);
            const glow = glowRange > 0.001 ? light.glow * clamp((facing - glowStart) / glowRange, 0, 1) ** light.glowPower * falloff : 0;
            const rim = light.edge * Math.max(0, 1 + edge / light.edgeWidth) * facing ** light.edgePower;
            const amount = Math.min(1, glow + rim);
            grey(caught, i, Math.round(127 * amount + 128), Math.round(255 * bends(pull)));
        }
    }
    return { columns, rows, across: pullAcross, down: pullDown, light: caught, shape: shapeMask };
}
/**
 * A lens's pull as numbers, for drawing the lens rather than filtering with
 * it (see drawn.ts): four to each device pixel, the pull across and down
 * (each from -1 to 1, as the map's greys are from 0 to 255), how far the
 * lens bends there at all, and how far inside the lens's shape it is, both
 * from 0 to 1 as the map's alphas are.
 */
function lensField(shape, options, density) {
    const { width, height } = shape;
    const columns = Math.max(1, Math.round(width * density));
    const rows = Math.max(1, Math.round(height * density));
    const data = new Float32Array(columns * rows * 4);
    const pullAt = puller(shape, options);
    const pull = { edge: 0, x: 0, y: 0, amount: 0 };
    for (let row = 0; row < rows; row++) {
        for (let column = 0; column < columns; column++) {
            pullAt(((column + 0.5) / columns) * width - width / 2, ((row + 0.5) / rows) * height - height / 2, pull);
            if (pull.edge >= 0)
                continue;
            const i = (row * columns + column) * 4;
            data[i] = pull.x * pull.amount;
            data[i + 1] = pull.y * pull.amount;
            data[i + 2] = Math.max(0, bends(pull));
            data[i + 3] = clamp(-pull.edge, 0, 1);
        }
    }
    return { columns, rows, data };
}
const encoded = new Map();
function encode(key, draw) {
    const cached = encoded.get(key);
    if (cached)
        return cached;
    const map = draw();
    const canvas = document.createElement("canvas");
    canvas.width = map.columns;
    canvas.height = map.rows;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    if (!context)
        return null;
    const image = context.createImageData(map.columns, map.rows);
    const png = (data) => {
        image.data.set(data);
        context.putImageData(image, 0, 0);
        return canvas.toDataURL();
    };
    const result = {
        across: png(map.across),
        down: png(map.down),
        light: png(map.light),
        shape: png(map.shape),
    };
    encoded.set(key, result);
    return result;
}
/** WebKit needs filters in bounding-box units. */
const boxUnits = () => /AppleWebKit\//.test(navigator.userAgent) && !/Chrom(?:e|ium)\//.test(navigator.userAgent);
exports.boxUnits = boxUnits;
const CHANNELS = ["1 0 0 0 0  0 0 0 0 0  0 0 0 0 0", "0 0 0 0 0  0 1 0 0 0  0 0 0 0 0", "0 0 0 0 0  0 0 0 0 0  0 0 1 0 0"];
const matrix = (input, values, result) => (0, svg_1.svg)("feColorMatrix", { in: input, type: "matrix", values, result });
const sum = (a, b, k2, k3, result) => (0, svg_1.svg)("feComposite", { in: a, in2: b, operator: "arithmetic", k2, k3, result });
// Lens k's rays added up as content of its own colour: each colour keeps a
// third of its alpha, so content that's partly transparent adds back up to
// what it was, and its colour is tripled after.
function spread(k) {
    return [
        ...CHANNELS.map((channel, i) => matrix(`ray-${k}-${i}`, `${channel}  0 0 0 0.3333 0`, `light-${k}-${i}`)),
        sum(`light-${k}-0`, `light-${k}-1`, 1, 1, `light-${k}-01`),
        sum(`light-${k}-01`, `light-${k}-2`, 1, 1, `spread-${k}`),
        matrix(`spread-${k}`, "3 0 0 0 0  0 3 0 0 0  0 0 3 0 0  0 0 0 1 0", `bent-${k}`),
    ];
}
// Lens k's rays added up as ink (see graph): with alpha M, the most any colour
// covers, and each colour i, covering a_i in ink of colour c_i, as
// a_i c_i + P (M - a_i), with P the page's white or black. Put together at
// half strength, a colour at a time, so no step runs past full, and doubled.
function inked(k, page) {
    const white = page === "light" ? 1 : 0;
    const steps = [];
    // Colour i alone, over black (its ink colour) or off white (one less it).
    const own = (i) => [0, 1, 2]
        .map((r) => (r === i ? `${[0, 1, 2].map((c) => (c === i ? (white ? -1 : 1) : 0)).join(" ")} 0 ${white}` : "0 0 0 0 0"))
        .join("  ") + "  0 0 0 1 0";
    CHANNELS.forEach((_, i) => {
        const ray = `ray-${k}-${i}`;
        steps.push(
        // How much it covers, as an opaque grey, to find the most.
        matrix(ray, "0 0 0 1 0  0 0 0 1 0  0 0 0 1 0  0 0 0 0 1", `cover-${k}-${i}`), 
        // Its coverage alone.
        matrix(ray, "0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0", `covers-${k}-${i}`), 
        // What its colour gives over black, or takes from white.
        matrix(ray, own(i), `inks-${k}-${i}`));
    });
    steps.push((0, svg_1.svg)("feBlend", { in: `cover-${k}-0`, in2: `cover-${k}-1`, mode: "lighten", result: `most-${k}-01` }), (0, svg_1.svg)("feBlend", { in: `most-${k}-01`, in2: `cover-${k}-2`, mode: "lighten", result: `most-${k}` }), matrix(`most-${k}`, `0 0 0 0 ${white}  0 0 0 0 ${white}  0 0 0 0 ${white}  1 0 0 0 0`, `inked-${k}`));
    let at = `inked-${k}`;
    CHANNELS.forEach((_, i) => {
        // Raise the alpha by the colour's coverage, then take it off again with
        // what the colour gives or takes, so every step stays in range.
        const [gain, loss] = white ? [`covers-${k}-${i}`, `inks-${k}-${i}`] : [`inks-${k}-${i}`, `covers-${k}-${i}`];
        steps.push(sum(at, gain, i === 0 ? 0.5 : 1, 0.5, `inked-${k}-${i}a`), sum(`inked-${k}-${i}a`, loss, 1, -0.5, `inked-${k}-${i}b`));
        at = `inked-${k}-${i}b`;
    });
    const double = (0, svg_1.svg)("feComponentTransfer", { in: at, result: `bent-${k}` });
    double.append((0, svg_1.svg)("feFuncA", { type: "linear", slope: 2, intercept: 0 }));
    steps.push(double);
    return steps;
}
// A filter that leaves the content as it is but for each lens's rim, where
// it's displaced by the lens's map, once for each of red, green and blue as
// the glass disperses, and lit unless the glass paints its own light. Each
// lens's maps and passes are kept to the lens's own box, as Aave's are, so
// moving a lens over large content redraws only the lens, and two passes
// over the whole content put each lens's result in place.
//
// Content that isn't ink is split by keeping a third of each colour's ray
// and adding them up, which suits content of its own colour. Ink's colour is
// mostly its alpha, which that averages, so ink is drawn as it would look:
// with the alpha of whichever colour covers most, and each colour's own
// coverage made up from what's taken to be under it, white on a light page
// and black on a dark one. That's exact wherever the colours cover alike, as
// in the middle of a label and along its antialiased edges; only the fringes
// between them take the page's colour on trust. It's drawn normally, with no
// blend mode, so it looks the same wherever the page puts it.
function graph(lenses, box, standIn) {
    const unit = box ? "objectBoundingBox" : "userSpaceOnUse";
    const filter = (0, svg_1.svg)("filter", { filterUnits: unit, primitiveUnits: unit, "color-interpolation-filters": "sRGB" });
    if (box) {
        for (const [key, value] of Object.entries({ x: 0, y: 0, width: 1, height: 1 }))
            filter.setAttribute(key, String(value));
    }
    const single = lenses.length === 1;
    const parts = lenses.map(({ maps, shine, blur, ink }, k) => {
        // What's merged across lenses keeps a plain name when there's one lens.
        const merged = (name) => (single ? name : `${name}-${k}`);
        const image = (href, result) => (0, svg_1.svg)("feImage", { href, preserveAspectRatio: "none", result });
        const boxed = [
            image(maps.across, `across-${k}`),
            image(maps.down, `down-${k}`),
            image(maps.light, merged("raw")),
            (0, svg_1.svg)("feFlood", { "flood-color": "rgb(128, 128, 128)", result: `neutral-${k}` }),
        ];
        if (standIn)
            boxed.push(image(maps.shape, merged("shape")));
        filter.append(...boxed);
        // Each pull, with an alpha of one half for the direction it doesn't pull in.
        for (const pull of ["across", "down"]) {
            const half = (0, svg_1.svg)("feComponentTransfer", { in: `${pull}-grey-${k}`, result: `${pull}-pull-${k}` });
            half.append((0, svg_1.svg)("feFuncA", { type: "linear", slope: 0, intercept: 0.5 }));
            filter.append((0, svg_1.svg)("feComposite", { in: `${pull}-${k}`, in2: `neutral-${k}`, operator: "over", result: `${pull}-grey-${k}` }), half);
        }
        // Each colour's ray: the content displaced as far as that colour bends.
        // The first pass reads the whole content, so it's kept to the box
        // outright; what follows from it stays there.
        const rays = CHANNELS.map((_, i) => {
            const across = (0, svg_1.svg)("feDisplacementMap", {
                in: "SourceGraphic",
                in2: `across-pull-${k}`,
                xChannelSelector: "R",
                yChannelSelector: "A",
                result: `across-${k}-${i}`,
            });
            const down = (0, svg_1.svg)("feDisplacementMap", {
                in: `across-${k}-${i}`,
                in2: `down-pull-${k}`,
                xChannelSelector: "A",
                yChannelSelector: "R",
                result: `ray-${k}-${i}`,
            });
            boxed.push(across);
            filter.append(across, down);
            return [across, down];
        });
        filter.append(...(ink ? inked(k, ink) : spread(k)));
        // The blur, laid on as far as the rim bends: from the shape map's grey.
        let soften;
        if (blur) {
            soften = (0, svg_1.svg)("feGaussianBlur", { in: `bent-${k}`, result: `soft-${k}` });
            const weight = image(maps.shape, `weight-${k}`);
            boxed.push(weight);
            filter.append(weight, (0, svg_1.svg)("feColorMatrix", { in: `weight-${k}`, type: "matrix", values: "0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  1 0 0 0 0", result: `bends-${k}` }), soften, (0, svg_1.svg)("feComposite", { in: `soft-${k}`, in2: `bends-${k}`, operator: "in", result: `soft-in-${k}` }), (0, svg_1.svg)("feComposite", { in: `bent-${k}`, in2: `bends-${k}`, operator: "out", result: `sharp-${k}` }), (0, svg_1.svg)("feComposite", { in: `soft-in-${k}`, in2: `sharp-${k}`, operator: "arithmetic", k2: 1, k3: 1, result: `softened-${k}` }));
        }
        const bent = blur ? `softened-${k}` : `bent-${k}`;
        // The light on the rim, from its grey: added as white, or on a light page
        // as shade multiplied in.
        let lit = bent;
        let light;
        if (shine > 0) {
            const white = `0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 1 0 ${-128 / 255}`;
            const add = (0, svg_1.svg)("feComposite", { in: `glint-${k}`, in2: bent, operator: "arithmetic", k2: shine, k3: 1, result: `lit-${k}` });
            filter.append((0, svg_1.svg)("feColorMatrix", { in: merged("raw"), type: "matrix", values: white, result: `glint-${k}` }), add);
            light = (share) => add.setAttribute("k2", String(shine * share));
            lit = `lit-${k}`;
        }
        else if (shine < 0) {
            const values = (by) => {
                const row = `0 0 ${by} 0 ${1 - (128 * by) / 255}`;
                return `${row}  ${row}  ${row}  0 0 0 0 1`;
            };
            const shade = (0, svg_1.svg)("feColorMatrix", { in: merged("raw"), type: "matrix", values: values(shine), result: `shade-${k}` });
            filter.append(shade, (0, svg_1.svg)("feComposite", { in: `shade-${k}`, in2: bent, operator: "arithmetic", k1: 1, result: `lit-${k}` }));
            light = (share) => shade.setAttribute("values", values(shine * share));
            lit = `lit-${k}`;
        }
        // Where the map covers, the bent content, split by the map's own alpha.
        filter.append((0, svg_1.svg)("feComposite", { in: lit, in2: merged("raw"), operator: "in", result: merged("inside") }));
        return { boxed, rays, soften, light };
    });
    if (!single) {
        for (const name of ["raw", "inside", ...(standIn ? ["shape"] : [])]) {
            const merge = (0, svg_1.svg)("feMerge", { result: name });
            lenses.forEach((_, k) => merge.append((0, svg_1.svg)("feMergeNode", { in: `${name}-${k}` })));
            filter.append(merge);
        }
    }
    // Elsewhere the content as it was, split by the maps' alpha the other way,
    // so the two add back up exactly where it fades. A stand-in is then cut to
    // the lens's shape.
    filter.append((0, svg_1.svg)("feComposite", { in: "SourceGraphic", in2: "raw", operator: "out", result: "outside" }), (0, svg_1.svg)("feComposite", { in: "inside", in2: "outside", operator: "arithmetic", k2: 1, k3: 1, result: "seen" }));
    if (standIn)
        filter.append((0, svg_1.svg)("feComposite", { in: "seen", in2: "shape", operator: "in" }));
    return { filter, parts };
}
// Places each lens's maps and passes over content `across` by `down` px.
function place(graph, placed, across, down, box) {
    if (!box) {
        for (const [key, value] of Object.entries({ x: 0, y: 0, width: across, height: down })) {
            graph.filter.setAttribute(key, String(value));
        }
    }
    placed.forEach((lens, k) => {
        const part = graph.parts[k];
        const spectrum = [1 + 0.2 * lens.dispersion, 1 + 0.1 * lens.dispersion, 1];
        part.rays.forEach(([pullAcross, pullDown], i) => {
            pullAcross.setAttribute("scale", String((box ? lens.reach / across : lens.reach) * spectrum[i]));
            pullDown.setAttribute("scale", String((box ? lens.reach / down : lens.reach) * spectrum[i]));
        });
        // A blur of nothing is a tiny one: some browsers draw nothing at all for 0.
        const blur = Math.max(lens.blur, 0.01);
        part.soften?.setAttribute("stdDeviation", box ? `${blur / across} ${blur / down}` : String(blur));
        part.light?.(lens.light ?? 1);
        const rect = box
            ? { x: lens.x / across, y: lens.y / down, width: lens.width / across, height: lens.height / down }
            : { x: lens.x, y: lens.y, width: lens.width, height: lens.height };
        for (const element of part.boxed) {
            for (const [key, value] of Object.entries(rect))
                element.setAttribute(key, String(value));
        }
    });
}
// CSS's names for a corner's shape, each as the k of superellipse(k). A
// browser that knows `corner-shape` gives every shape that way when asked,
// by name or not.
const SHAPES = new Map([
    ["round", 1],
    ["squircle", 2],
    ["square", Infinity],
    ["bevel", 0],
    ["scoop", -1],
    ["notch", -Infinity],
]);
// How square the glass's corners are, as its `corner-shape` has them: the k of
// superellipse(k), 1 for round ones, which every corner is where the browser
// has no such property. One corner speaks for all four, as with the radius.
function squareness(style) {
    const shape = style.getPropertyValue("corner-top-left-shape").trim();
    const named = SHAPES.get(shape);
    if (named !== undefined)
        return named;
    const k = /^superellipse\(\s*(.+?)\s*\)$/.exec(shape)?.[1];
    if (!k)
        return 1;
    if (k.endsWith("infinity"))
        return k.startsWith("-") ? -Infinity : Infinity;
    const value = parseFloat(k);
    return Number.isFinite(value) ? value : 1;
}
// From here up a corner is within a thousandth of its radius of square.
const SQUARE = 10;
/**
 * The glass's size, its corner radius, in px, and how square its corners
 * are, or null while it has no size. Corners less square than round ones, cut
 * straight across or scooped out, are taken as round.
 */
function shapeOf(glass, style = getComputedStyle(glass)) {
    const width = glass.offsetWidth;
    const height = glass.offsetHeight;
    if (!width || !height)
        return null;
    const corner = style.borderTopLeftRadius;
    const k = squareness(style);
    // A square corner has no radius, whatever its border-radius says.
    const radius = k >= SQUARE
        ? 0
        : Math.min(width / 2, height / 2, corner.endsWith("%") ? (Math.min(width, height) * parseFloat(corner)) / 100 : parseFloat(corner) || 0);
    return k > 1 && radius > 0 ? { width, height, radius, exponent: 2 ** k } : { width, height, radius };
}
/** What says whether glass bends: `data-glisse-refraction="off"`, on it or on anything above it, and the nearest one says. */
exports.REFRACTION = "data-glisse-refraction";
/** Whether the glass is to stay flat: frosted, tinted and lit at its rim, but bending nothing. */
const flat = (glass) => glass.closest(`[${exports.REFRACTION}]`)?.getAttribute(exports.REFRACTION) === "off";
exports.flat = flat;
/** What a lens reads off its glass: how far it reaches, in px, and how far its colours split. */
function tuning(style, shape, options) {
    // The page's shine is negative on a light page, where the rim darkens.
    const page = parseFloat(style.getPropertyValue("--lg-lens-shine")) || 0;
    const tuned = options.strengthProperty ? parseFloat(style.getPropertyValue(options.strengthProperty)) : NaN;
    const own = page > 0 ? (options.darkStrength ?? options.strength) : options.strength;
    const strength = Number.isFinite(tuned) ? tuned : own;
    const split = options.dispersionProperty ? parseFloat(style.getPropertyValue(options.dispersionProperty)) : NaN;
    const dispersion = Number.isFinite(split) ? Math.max(0, split) : options.dispersion;
    const reach = strength * (options.bezel ? depthOf(shape, options) : Math.min(shape.width, shape.height));
    return { reach, dispersion, page };
}
// Draws the map for the glass's size, shape and light, or takes it from the
// cache, along with the reach, dispersion and shine read off the glass.
function fit(glass, options, sized = glass) {
    const style = getComputedStyle(glass);
    const shape = sized === glass ? shapeOf(glass, style) : shapeOf(sized);
    if (!shape)
        return null;
    const { width, height, radius } = shape;
    const { reach: bent, dispersion, page } = tuning(style, shape, options);
    // Flat glass keeps its lens, for the light on its rim, and bends nothing through it.
    const bends = !(0, exports.flat)(glass);
    const reach = bends ? bent : 0;
    const shine = options.paintsLight ? 0 : options.shine === undefined ? page : Math.sign(page) * options.shine;
    const density = Math.min(devicePixelRatio || 1, 2);
    // Glass that paints its own light uses only where the map bends, which is
    // the same on any page.
    const theme = page < 0 && !options.paintsLight ? LIGHT : DARK;
    const light = options.edgeWidth === undefined ? theme : { ...theme, edgeWidth: options.edgeWidth };
    const key = [width, height, radius, shape.exponent ?? 2, density, JSON.stringify(light), JSON.stringify(options)].join("|");
    const maps = encode(key, () => lensMap(shape, options, light, density));
    const blur = bends ? (options.blur ?? 0) : 0;
    // The page's shine is negative on a light page.
    const ink = options.ink ? (page < 0 ? "light" : "dark") : undefined;
    return maps ? { maps, key: `${key}|${shine}|${ink}`, shine, ink, blur, reach, dispersion, width, height } : null;
}
const surfaces = new Map();
let made = 0;
// Filters the content for wherever its active lenses stand now, giving the
// filter a new id whenever any of them has moved.
function render(surface) {
    const { content } = surface;
    const from = content.getBoundingClientRect();
    // A drawing has no offset size; its own, before any scale on it, is its client's.
    const across = content.offsetWidth ?? (content.clientWidth || from.width);
    const down = content.offsetHeight ?? (content.clientHeight || from.height);
    const shown = [];
    if (across && down) {
        // Each lens's box in the content's own pixels, past any scale on either.
        const unit = from.width / across || 1;
        for (const member of surface.members) {
            const at = member.glass.getBoundingClientRect();
            if (!member.fit || !at.width || !at.height)
                continue;
            const width = at.width / unit;
            const height = at.height / unit;
            // The glass may be scaled, as when it lifts: its reach is with it.
            const reach = member.fit.reach * (Math.min(width, height) / Math.min(member.fit.width, member.fit.height)) * member.amount;
            const { dispersion } = member.fit;
            const blur = member.fit.blur * member.amount;
            const light = member.options.lightLifts ? member.amount : 1;
            member.placed = { x: (at.left - from.left) / unit, y: (at.top - from.top) / unit, width, height, reach, dispersion, blur, light };
            shown.push(member);
        }
    }
    if (!shown.length) {
        surface.placed = "";
        content.style.removeProperty("filter");
        if (surface.standIn)
            content.style.removeProperty("visibility");
        surface.standIn = false;
        return;
    }
    const box = (0, exports.boxUnits)();
    const standIn = shown.some((member) => member.replaces);
    surface.standIn = standIn;
    const structure = shown.map((member) => member.fit.key).join("\n") + (standIn ? "\nstand-in" : "");
    if (structure !== surface.built || !surface.graph) {
        surface.graph?.filter.remove();
        surface.graph = graph(shown.map((member) => member.fit), box, standIn);
        (0, svg_1.container)().append(surface.graph.filter);
        surface.built = structure;
        surface.placed = "";
    }
    const placed = shown.map((member) => member.placed);
    const next = [
        across,
        down,
        ...placed.flatMap(({ x, y, width, height, reach, dispersion, blur, light = 1 }) => [x, y, width, height, reach, dispersion, blur, light]),
    ]
        .map((value) => value.toFixed(2))
        .join(" ");
    if (next === surface.placed)
        return;
    surface.placed = next;
    place(surface.graph, placed, across, down, box);
    surface.graph.filter.id = `${surface.name}-${++surface.version}`;
    content.style.filter = `url("#${surface.graph.filter.id}")`;
    for (const member of shown) {
        if (!member.replaces)
            continue;
        content.style.visibility = "visible";
        // What's replaced keeps everything but the lens's shape.
        const { x, y, width, height } = member.placed;
        const behind = member.replaces.getBoundingClientRect();
        const unit = from.width / across || 1;
        mask(member.replaces, {
            image: `url("${member.fit.maps.shape}"), linear-gradient(#000, #000)`,
            position: `${x + (from.left - behind.left) / unit}px ${y + (from.top - behind.top) / unit}px, 0 0`,
            size: `${width}px ${height}px, 100% 100%`,
        });
    }
}
/** Calls back once the page has a moment to spare; the function returned calls that off. */
function whenIdle(callback) {
    if ("requestIdleCallback" in window) {
        const handle = requestIdleCallback(callback, { timeout: 500 });
        return () => cancelIdleCallback(handle);
    }
    const handle = setTimeout(callback, 50);
    return () => clearTimeout(handle);
}
// When the page was last pressed, dragged or typed at, and whether a press is still down.
let touched = -Infinity;
let held = false;
let listening = false;
const pressing = new Set();
const releasing = new Set();
const touch = () => {
    touched = Date.now();
};
const listen = () => {
    if (listening)
        return;
    listening = true;
    const options = { capture: true, passive: true };
    for (const type of ["pointerdown", "pointerup", "keydown"])
        window.addEventListener(type, touch, options);
    window.addEventListener("pointerdown", () => {
        held = true;
        for (const pressed of [...pressing])
            pressed();
    }, options);
    const release = () => {
        if (!held)
            return;
        held = false;
        for (const released of [...releasing])
            released();
    };
    for (const type of ["pointerup", "pointercancel", "blur"])
        window.addEventListener(type, release, options);
    // A press let go of where the page doesn't hear of it is over by the next move without a button.
    window.addEventListener("pointermove", (event) => {
        if (event.buttons) {
            held = true;
            touch();
        }
        else
            release();
    }, options);
};
/** Calls back whenever a press begins anywhere on the page; the function returned stops that. */
function onPress(callback) {
    listen();
    pressing.add(callback);
    return () => void pressing.delete(callback);
}
// How long after the last press or key the page counts as left alone, and
// how long a rehearsal waits for that before it goes ahead regardless
// (unless a press is down: see whenCalm).
const CALM = 600;
const PATIENCE = 4000;
/**
 * `whenIdle`, once the page has been left alone and nothing on it is moving.
 * A control that comes into the page as part of something happening, as
 * inside a sheet that's opening, would otherwise rehearse in the middle of
 * it: a browser calls the gaps between an animation's frames idle.
 */
function whenCalm(callback) {
    listen();
    let since = Date.now();
    let cancel = () => { };
    let timer = 0;
    const check = () => {
        // Patience runs out on a page that keeps moving, never on a press that's
        // still down: what's drawn ahead in the middle of a drag is drawn over
        // whatever the drag is redrawing. It starts over once the press is let go.
        if (held) {
            const released = () => {
                releasing.delete(released);
                since = Date.now();
                check();
            };
            releasing.add(released);
            cancel = () => void releasing.delete(released);
            return;
        }
        if (((0, spring_1.within)(touched, CALM) || (0, spring_1.springing)()) && (0, spring_1.within)(since, PATIENCE)) {
            timer = window.setTimeout(check, 100);
            return;
        }
        cancel = whenIdle(callback);
    };
    check();
    return () => {
        clearTimeout(timer);
        cancel();
    };
}
/** `whenIdle`, on a page that's shown: a hidden page gets no frames, so there it waits until it is. */
function whenShown(callback) {
    let cancel = () => { };
    const start = () => {
        if (document.hidden)
            return;
        document.removeEventListener("visibilitychange", start);
        cancel = whenIdle(callback);
    };
    document.addEventListener("visibilitychange", start);
    start();
    return () => {
        document.removeEventListener("visibilitychange", start);
        cancel();
    };
}
/** Whether nothing should be drawn ahead: on a page that isn't shown, where frames don't come, or for someone who's asked for less to move or less transparency. */
const quiet = () => document.hidden || matchMedia("(prefers-reduced-transparency: reduce), (prefers-contrast: more), (prefers-reduced-motion: reduce)").matches;
exports.quiet = quiet;
/** Whether `control` isn't laid out, so has no first lift to draw ahead: off the page, undisplayed, or where nothing is drawn at all, as under a test's DOM. */
const unseen = (control) => !control.getClientRects().length;
exports.unseen = unseen;
/**
 * The style that lays a copy of a control over it, all but transparent and
 * out of reach: where a first lift is drawn ahead of the first press, with
 * what the control itself will be drawn with.
 */
const over = (control) => {
    // Sized from the control's own box rather than its whole-pixel offset
    // size, so that a control laid out on a fraction of a pixel is met exactly.
    const style = getComputedStyle(control);
    const edge = (side) => parseFloat(style[`border${side}Width`]) || 0;
    return (`position:absolute;inset:${-edge("Top")}px auto auto ${-edge("Left")}px;box-sizing:border-box;` +
        `width:calc(100% + ${edge("Left") + edge("Right")}px);height:calc(100% + ${edge("Top") + edge("Bottom")}px);` +
        `margin:0;opacity:0.01;pointer-events:none`);
};
exports.over = over;
/**
 * A copy of a control laid over it (see `over`), for a first lift to be
 * drawn on ahead of the first press: inside the control, so that nothing
 * around it gains a sibling; out of reach of pointer, keyboard and screen
 * reader; and nameless and roleless, so that a page that looks controls up,
 * or sends a form, finds only the real one.
 */
const HOOKS = ["data-testid", "data-test-id", "data-test", "data-cy", "data-qa"];
function understudy(control) {
    const copy = control.cloneNode(true);
    // Nothing a page, or a test of it, finds the control by is left on its copy.
    for (const named of [copy, ...copy.querySelectorAll("*")]) {
        for (const name of ["id", "role", "name", ...HOOKS])
            named.removeAttribute(name);
    }
    copy.inert = true;
    copy.setAttribute("aria-hidden", "true");
    copy.style.cssText += `;${(0, exports.over)(control)}`;
    control.append(copy);
    return copy;
}
/**
 * A browser readies what a lifted control is drawn with only as it's first
 * drawn, which holds the first lift up by a few frames. So while the page is
 * idle, `lift` is called with a fiftieth of a lift, too little to see, and
 * four frames on with none, unless the control is `held` by then. The
 * function returned calls it off.
 */
function liftAhead(lift, held) {
    let frames = 0;
    const cancel = whenShown(() => {
        if (held() || (0, exports.quiet)())
            return;
        frames = 4;
        lift(0.02);
        const next = () => {
            if (!frames)
                return;
            if (--frames)
                return void requestAnimationFrame(next);
            if (!held())
                lift(0);
        };
        requestAnimationFrame(next);
    });
    return () => {
        cancel();
        frames = 0;
    };
}
const MASKING = ["image", "position", "size", "repeat", "composite"];
// Masks an element with its layers excluding each other, or clears its mask.
function mask(element, layers) {
    for (const part of MASKING) {
        element.style.removeProperty(`-webkit-mask-${part}`);
        element.style.removeProperty(`mask-${part}`);
    }
    if (!layers)
        return;
    const values = { ...layers, repeat: "no-repeat", composite: "exclude" };
    for (const part of MASKING) {
        // Older WebKit knows only the prefixed names, and calls exclude xor.
        element.style.setProperty(`-webkit-mask-${part}`, part === "composite" ? "xor" : values[part]);
        element.style.setProperty(`mask-${part}`, values[part]);
    }
}
/**
 * Makes `glass` a lens over `content`, which must have room for the whole
 * lens. Given `replaces`, the content is a stand-in for it under the glass:
 * the content is shown only within the lens (keep it hidden otherwise), and
 * `replaces` is hidden there. Unless the glass paints its own light, the
 * glass's `--lg-lens-shine` sets the light on its rim: above 0 it brightens,
 * below 0 it darkens, as on a light page. Both it and the strength property
 * are read each time the lens becomes active or is refitted.
 */
function createLens(glass, content, options, replaces) {
    let surface = surfaces.get(content);
    if (!surface) {
        surface = {
            content,
            lenses: 0,
            members: [],
            name: `glisse-lens-${made++}`,
            standIn: false,
            built: "",
            placed: "",
            version: 0,
        };
        surfaces.set(content, surface);
    }
    const shared = surface;
    shared.lenses++;
    const member = { glass, options, replaces, amount: 1 };
    let active = false;
    const prepare = () => {
        member.fit = fit(glass, options) ?? undefined;
    };
    const lens = {
        setActive(next) {
            if (next === active)
                return;
            active = next;
            if (active) {
                shared.members.push(member);
                prepare();
            }
            else {
                shared.members.splice(shared.members.indexOf(member), 1);
                if (replaces)
                    mask(replaces);
            }
            render(shared);
        },
        update(amount) {
            if (amount !== undefined)
                member.amount = clamp(amount, 0, 1);
            if (active)
                render(shared);
        },
        refit() {
            if (!active)
                return;
            prepare();
            render(shared);
        },
        destroy() {
            lens.setActive(false);
            if (--shared.lenses > 0)
                return;
            shared.graph?.filter.remove();
            surfaces.delete(content);
        },
    };
    return lens;
}
/**
 * Bends the glass's backdrop with the same lens, unlit, as the glass bends
 * content of its own: a filter of its own, set as `--lg-filter` for its
 * `backdrop-filter`, rescaled as its bend grows. Its maps are those of the
 * glass's other lenses with the same options, so cost nothing more.
 */
function createBackdropLens(glass, options) {
    const name = `glisse-bend-${made++}`;
    let fitted = null;
    let built = null;
    let key = "";
    let amount = 0;
    let version = 0;
    const draw = () => {
        if (!fitted || !built)
            return;
        const { width, height, dispersion, blur } = fitted;
        const reach = fitted.reach * amount;
        place(built, [{ x: 0, y: 0, width, height, reach, dispersion, blur: blur * amount }], width, height, false);
        built.filter.id = `${name}-${++version}`;
        glass.style.setProperty("--lg-filter", `url("#${built.filter.id}")`);
    };
    return {
        update(next) {
            // In twentieths: each change rebuilds the backdrop's filter.
            next = Math.round(clamp(next, 0, 1) * 20) / 20;
            if (next === amount)
                return;
            amount = next;
            draw();
        },
        refit() {
            fitted = fit(glass, options);
            if (!fitted)
                return;
            if (fitted.key !== key) {
                built?.filter.remove();
                built = graph([{ maps: fitted.maps, shine: 0, blur: fitted.blur }], false, false);
                (0, svg_1.container)().append(built.filter);
                key = fitted.key;
            }
            draw();
        },
        destroy() {
            built?.filter.remove();
            built = null;
            glass.style.removeProperty("--lg-filter");
        },
    };
}
const backdrops = new Map();
/**
 * Fits glass that bends its own backdrop, as only Chromium can: a lens's
 * filter drawn for the glass's box, set as `--lg-filter` for its
 * `backdrop-filter`.
 */
function fitBackdropLens(glass, options, sized = glass) {
    const fitted = fit(glass, options, sized);
    if (!fitted)
        return;
    const { maps, key, shine, reach, dispersion, width, height } = fitted;
    const id = `${key}|${reach}|${dispersion}`;
    let name = backdrops.get(id);
    if (!name) {
        const built = graph([{ maps, shine }], false, false);
        place(built, [{ x: 0, y: 0, width, height, reach, dispersion, blur: 0 }], width, height, false);
        name = `glisse-backdrop-${backdrops.size}`;
        built.filter.id = name;
        (0, svg_1.container)().append(built.filter);
        backdrops.set(id, name);
    }
    glass.style.setProperty("--lg-filter", `url("#${name}") var(--lg-finish, saturate(1.5))`);
}

};
defs["./internal/optics"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.drawsGlass = exports.drawsWhole = void 0;
exports.finishOf = finishOf;
exports.placed = placed;
exports.bevel = bevel;
exports.createOpticLens = createOpticLens;
const lens_1 = require("./lens");
// Glass over a picture, a video or a canvas draws all of itself. What's
// behind it is already pixels, so it's made a texture straight from the
// element, and one shader draws the glass's whole face from it, the same in
// every browser: bent through the bevel as Apple's own shader bends it, each
// colour a little further than the last, softened as far as the glass
// frosts, then saturated and tinted as the glass's CSS would.
//
// The bend is the system's: a point `depth` in from the edge by a share x of
// the bevel's width shows what's `bend * (1 - sqrt((2 - x) * x))` further
// in, along the way in from the rim. A bevel as wide as the glass makes it a
// dome, bending all the way to its middle: a lens.
//
// A still picture is uploaded once, and its glass drawn again only when it
// moves. A video or a canvas is uploaded each frame it's on screen, once
// however many glasses are over it.
const MEDIA = /^(IMG|VIDEO|CANVAS)$/;
const VERTEX = `#version 300 es
out vec2 st;
void main() {
  vec2 corner = vec2(gl_VertexID == 1 ? 3.0 : -1.0, gl_VertexID == 2 ? 3.0 : -1.0);
  st = vec2(corner.x + 1.0, 1.0 - corner.y) * 0.5;
  gl_Position = vec4(corner, 0.0, 1.0);
}`;
// Lengths are in the canvas's pixels. `under` is the media, which lies over
// `span` pixels with the glass's corner `origin` into it, `finest` being how
// many of its texels a pixel covers, as a level of detail.
//
// The colours split as the system's foreground pass splits them: seven
// readings along the bend, red weighted to the far end, blue to the near,
// green between.
const FRAGMENT = `#version 300 es
precision highp float;
uniform sampler2D under;
uniform vec2 size;
uniform float radius;
uniform float curve;
uniform float turn;
uniform float depth;
uniform float bend;
uniform float split;
uniform float zoom;
uniform float soft;
uniform float finest;
uniform vec2 origin;
uniform vec2 span;
uniform float saturation;
uniform float gain;
uniform vec3 light;
uniform vec4 tint;
uniform float backed;
uniform int count;
uniform vec4 boxes[4];
uniform float rounds[4];
uniform float curves[4];
uniform vec4 paints[4];
in vec2 st;
out vec4 colour;

// A coarse level read once shows its texels as blocks. Nine readings a texel
// apart, weighted as a Gaussian, one level finer, are as soft and smooth.
vec3 media(vec2 point, float level) {
  vec2 uv = (origin + point) / span;
  if (level < 0.5) return textureLod(under, uv, level).rgb;
  float finer = max(level - 1.0, 0.0);
  vec2 step_ = exp2(finer) / vec2(textureSize(under, 0));
  vec3 sum = textureLod(under, uv, finer).rgb * 4.0;
  sum += (textureLod(under, uv + vec2(step_.x, 0.0), finer).rgb + textureLod(under, uv - vec2(step_.x, 0.0), finer).rgb +
          textureLod(under, uv + vec2(0.0, step_.y), finer).rgb + textureLod(under, uv - vec2(0.0, step_.y), finer).rgb) * 2.0;
  sum += textureLod(under, uv + step_, finer).rgb + textureLod(under, uv - step_, finer).rgb +
         textureLod(under, uv + vec2(step_.x, -step_.y), finer).rgb + textureLod(under, uv + vec2(-step_.x, step_.y), finer).rgb;
  return sum / 16.0;
}

// The way a corner's curve faces where it passes through a point, the curve
// being x^e + y^e = 1: e is 2 for a circle's and more for a squarer one, as
// CSS's corner-shape has it (see lens.ts). The larger of the two is brought
// to 1 first, as a high power of a small number is nothing at all.
vec2 facing(vec2 at, float e) {
  return normalize(pow(at / max(at.x, at.y), vec2(e - 1.0)));
}

// The point of that curve in line with a point, from the corner's centre.
vec2 onto(vec2 at, float e) {
  float most = max(at.x, at.y);
  return at / (most * pow(pow(at.x / most, e) + pow(at.y / most, e), 1.0 / e));
}

// How far outside a rounded box's edge a point is, given how far past the
// centre of its nearest corner it is, the corner being r across. In a corner
// squarer than a circle's there's no formula for it: from the point of the
// curve it's in line with, it's a few steps along the curve to the nearest.
float outside(vec2 corner, float r, float e) {
  if (e == 2.0 || r <= 0.0 || corner.x <= 0.0 || corner.y <= 0.0)
    return length(max(corner, 0.0)) + min(max(corner.x, corner.y), 0.0) - r;
  vec2 at = corner / r;
  vec2 near = onto(at, e);
  for (int i = 0; i < 6; i++) {
    vec2 along = facing(near, e).yx * vec2(-1.0, 1.0);
    near = onto(max(near + along * dot(at - near, along), 1e-6), e);
  }
  return sign(dot(at - near, facing(near, e))) * distance(at, near) * r;
}

// What's under the glass at a point: the media, if there is any, then each
// layer over it, a rounded box of one colour, softened as far as the frost.
vec4 seen(vec2 point, float level) {
  vec4 shown = backed > 0.5 ? vec4(media(point, level), 1.0) : vec4(0.0);
  float feather = max(1.0, exp2(soft) * 0.5);
  for (int i = 0; i < 4; i++) {
    if (i >= count) break;
    float away = outside(abs(point - boxes[i].xy) - boxes[i].zw + rounds[i], rounds[i], curves[i]);
    float cover = clamp(0.5 - away / feather, 0.0, 1.0) * paints[i].a;
    shown = shown * (1.0 - cover) + vec4(paints[i].rgb * cover, cover);
  }
  return shown;
}

void main() {
  vec2 point = st * size;
  vec2 from = point - size * 0.5;
  float edge = outside(abs(from) - size * 0.5 + radius, radius, curve);

  // The way in from the rim, turned smoothly round each corner.
  vec2 round = abs(from) - size * 0.5 + turn;
  vec2 out_ = round.x > 0.0 && round.y > 0.0
    ? sign(from) * (curve == 2.0 ? normalize(round) : facing(round, curve))
    : round.x > round.y ? vec2(sign(from.x), 0.0) : vec2(0.0, sign(from.y));

  float x = clamp(-edge / max(depth, 0.001), 0.0, 1.0);
  float pull = bend * (1.0 - sqrt((2.0 - x) * x));
  vec2 base = size * 0.5 + from / zoom - out_ * pull;
  vec2 spread = out_ * pull * split;
  // What's bent is also squeezed, so it's read a little softer.
  float level = max(0.0, finest + soft);

  vec4 shown;
  if (dot(spread, spread) < 0.04) {
    shown = seen(base, level);
  } else {
    // Read as softly as the readings are apart, so the colours run into each other and don't band.
    float wide = max(level, finest + log2(max(length(spread) / 3.0, 1.0)));
    vec4 a = seen(base + spread, wide);
    vec4 b = seen(base + spread * 0.6667, wide);
    vec4 c = seen(base + spread * 0.3333, wide);
    vec4 d = seen(base, wide);
    vec4 e = seen(base - spread * 0.3333, wide);
    vec4 f = seen(base - spread * 0.6667, wide);
    vec4 g = seen(base - spread, wide);
    shown = vec4(
      (a.r + b.r * 0.6667 + c.r * 0.3333) * 0.5,
      (b.g * 0.3333 + c.g * 0.6667 + d.g + e.g * 0.6667 + f.g * 0.3333) / 3.0,
      (e.b * 0.3333 + f.b * 0.6667 + g.b) * 0.5,
      (a.a + b.a + c.a + d.a + e.a + f.a + g.a) / 7.0
    );
  }

  // Colours are held times their alpha.
  shown.rgb = min(shown.rgb * gain, shown.a);
  float grey = dot(shown.rgb, vec3(0.2126, 0.7152, 0.0722));
  shown.rgb = clamp(mix(vec3(grey), shown.rgb, saturation), 0.0, shown.a);
  shown = shown * (1.0 - tint.a) + vec4(tint.rgb * tint.a, tint.a);

  // The rim catches the light as the system's key and fill highlights do: a
  // fine line along the edge and a soft glow inside it, brightest where they
  // face the light from the upper left and, less, its echo from the lower right.
  if (light.y > 0.0) {
    float line = clamp(1.0 + edge / light.x, 0.0, 1.0);
    float glow = clamp(1.0 + edge / light.z, 0.0, 1.0);
    float key = clamp(dot(out_, vec2(-0.7071, -0.7071)), 0.0, 1.0);
    float fill = clamp(dot(out_, vec2(0.7071, 0.7071)), 0.0, 1.0);
    float lit = light.y * (0.3 + 0.7 * max(key, 0.6 * fill)) * max(line * line, 0.45 * glow * glow);
    shown = shown * (1.0 - lit) + vec4(lit);
  }
  colour = shown * clamp(0.5 - edge, 0.0, 1.0);
}`;
const UNIFORMS = [
    "size",
    "radius",
    "curve",
    "turn",
    "depth",
    "bend",
    "split",
    "zoom",
    "soft",
    "finest",
    "origin",
    "span",
    "saturation",
    "gain",
    "light",
    "tint",
    "backed",
    "count",
    "boxes",
    "rounds",
    "curves",
    "paints",
];
let shared;
// How many contexts were lost one after another, each soon after it was made.
let losses = 0;
let made = 0;
function stage() {
    if (shared !== undefined)
        return shared;
    shared = null;
    if (typeof document === "undefined")
        return null;
    try {
        shared = build();
    }
    catch {
        // No WebGL 2 to be had: the glass bends its backdrop another way.
    }
    return shared;
}
function build() {
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext?.("webgl2", { antialias: false, depth: false, stencil: false, premultipliedAlpha: true });
    const pen = document.createElement("canvas").getContext?.("2d", { willReadFrequently: true });
    if (!gl || !pen)
        return null;
    const program = gl.createProgram();
    for (const [type, source] of [
        [gl.VERTEX_SHADER, VERTEX],
        [gl.FRAGMENT_SHADER, FRAGMENT],
    ]) {
        const shader = gl.createShader(type);
        gl.shaderSource(shader, source);
        gl.compileShader(shader);
        gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS))
        return null;
    gl.useProgram(program);
    gl.uniform1i(gl.getUniformLocation(program, "under"), 0);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    gl.enable(gl.SCISSOR_TEST);
    // A lost context comes back as a new stage, and every texture with it;
    // one lost again and again isn't asked for any more.
    canvas.addEventListener("webglcontextlost", () => {
        // One the browser took back from a hidden page says nothing of the next,
        // and one that lasted a while was a good one.
        if (document.visibilityState !== "hidden")
            losses = performance.now() - made > 10000 ? 1 : losses + 1;
        shared = losses > 3 ? null : undefined;
        for (const source of sources.values())
            source.texture = null;
    }, { once: true });
    made = performance.now();
    // WebKit readies a shader for the GPU only as it first draws with it, which holds a frame up for some 50ms: it
    // draws once now, so the first glass to be lifted doesn't wait for that.
    const blank = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, blank);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
    gl.viewport(0, 0, 1, 1);
    gl.scissor(0, 0, 1, 1);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    pen.drawImage(canvas, 0, 0);
    gl.deleteTexture(blank);
    const at = Object.fromEntries(UNIFORMS.map((name) => [name, gl.getUniformLocation(program, name)]));
    return { canvas, gl, at, largest: Math.min(Number(gl.getParameter(gl.MAX_TEXTURE_SIZE)) || 4096, 8192), pen };
}
// How long a picture read for glass is kept once no glass is over it, in ms:
// a menu opened over it again, as one asked for at the pointer is time after
// time, then has it ready, where reading it anew would hold up its first frame.
const KEPT = 30000;
const sources = new Map();
/** The media's own size, in its pixels, or null until it has one. */
function natural(media) {
    const [width, height] = media instanceof HTMLImageElement
        ? [media.naturalWidth, media.naturalHeight]
        : media instanceof HTMLVideoElement
            ? [media.videoWidth, media.videoHeight]
            : [media.width, media.height];
    if (!width || !height)
        return null;
    if (media instanceof HTMLImageElement && !media.complete)
        return null;
    if (media instanceof HTMLVideoElement && media.readyState < 2)
        return null;
    return [width, height];
}
// What the media shows now. A video says when it has a new frame, where the
// browser tells (its time moves on between frames too); a canvas can't say,
// so it's taken to change every frame.
const showing = ({ media, shot }, frame) => media instanceof HTMLImageElement ? decodedAs(media) : media instanceof HTMLVideoElement ? (shot ?? media.currentTime) : frame;
const decodes = new WeakMap();
// WebKit gives a texture black for a picture it has loaded but not yet
// decoded, and says nothing when it has: a picture shows something else once
// it's decoded, so it's taken again then.
function decodedAs(picture) {
    const of = picture.currentSrc || picture.src;
    if (typeof picture.decode !== "function")
        return of;
    let decode = decodes.get(picture);
    if (decode?.of !== of) {
        const made = { of, done: false };
        decodes.set(picture, (decode = made));
        const settle = () => void (made.done = true);
        picture.decode().then(settle, settle);
    }
    return decode.done ? of : `${of} `;
}
// Follows the media for as long as glass is over it: a picture or video that
// loads something else may be readable where the last wasn't, and a video's
// frames are counted as they're shown.
function watch(source) {
    const video = source.media;
    if (video instanceof HTMLCanvasElement)
        return;
    const loaded = () => {
        if (!source.barred)
            return;
        source.barred = false;
        const again = [...source.again];
        source.again.clear();
        for (const draw of again)
            draw();
    };
    const event = video instanceof HTMLVideoElement ? "loadeddata" : "load";
    video.addEventListener(event, loaded);
    source.unwatch = () => video.removeEventListener(event, loaded);
    if (!(video instanceof HTMLVideoElement) || !video.requestVideoFrameCallback)
        return;
    source.shot = 0;
    const next = () => {
        if (!source.held)
            return;
        source.shot++;
        video.requestVideoFrameCallback(next);
    };
    video.requestVideoFrameCallback(next);
}
/** Brings the source's texture up to date. False until there's something to show. */
function refresh(on, source, frame) {
    if (source.barred)
        return false;
    if (source.frame === frame)
        return !!source.texture;
    source.frame = frame;
    const { media } = source;
    // Taken off the page, it's shown as it last was: a canvas removed may have nothing left to read.
    if (!media.isConnected)
        return !!source.texture;
    if (media instanceof HTMLCanvasElement)
        painted = true;
    const own = natural(media);
    if (!own)
        return !!source.texture;
    const shows = showing(source, frame);
    if (source.texture && shows === source.shows)
        return true;
    const { gl } = on;
    if (!source.texture) {
        source.texture = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, source.texture);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    }
    else
        gl.bindTexture(gl.TEXTURE_2D, source.texture);
    try {
        const fits = Math.min(1, on.largest / own[0], on.largest / own[1]);
        if (fits < 1) {
            // Too large for a texture: scaled down on a canvas first.
            const paper = on.pen.canvas;
            paper.width = Math.floor(own[0] * fits);
            paper.height = Math.floor(own[1] * fits);
            on.pen.drawImage(media, 0, 0, paper.width, paper.height);
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, paper);
            [source.width, source.height] = [paper.width, paper.height];
        }
        else {
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, media);
            [source.width, source.height] = own;
        }
    }
    catch {
        source.barred = true;
        gl.deleteTexture(source.texture);
        source.texture = null;
        for (const lens of source.lenses)
            lens.bar();
        return false;
    }
    gl.generateMipmap(gl.TEXTURE_2D);
    source.shows = shows;
    source.version++;
    return true;
}
/** How far a filter's `name()` goes, as a number: 1 where it has none. */
function amountOf(filter, name) {
    const [, amount, percent] = new RegExp(`${name}\\(\\s*([\\d.]+)(%?)\\s*\\)`).exec(filter) ?? [];
    return amount ? parseFloat(amount) / (percent ? 100 : 1) : 1;
}
/**
 * How glass finishes what's behind it before its tint, as styles.css does:
 * brightened by `gain`, which clips its highlights, then saturated. Read from
 * its `--lg-filter` where that's set, else from `--lg-gain` and `--lg-saturate`.
 */
function finishOf(style) {
    const filter = style.getPropertyValue("--lg-filter");
    if (filter.trim())
        return { gain: amountOf(filter, "brightness"), saturation: amountOf(filter, "saturate") };
    const gain = parseFloat(style.getPropertyValue("--lg-gain"));
    const saturation = parseFloat(style.getPropertyValue("--lg-saturate"));
    return { gain: Number.isFinite(gain) ? gain : 1, saturation: Number.isFinite(saturation) ? saturation : 1.5 };
}
/** Where the media's pixels lie on the page: its box, as `object-fit` and `object-position` place them in it. */
function placed(media, own, style) {
    const box = media.getBoundingClientRect();
    const fit = style.objectFit;
    if (fit === "fill" || !fit)
        return box;
    const across = box.width / own[0];
    const down = box.height / own[1];
    let scale = fit === "cover" ? Math.max(across, down) : fit === "contain" ? Math.min(across, down) : 1;
    // `none` shows the media at its own size, as the layout sizes it; a transform scales that too.
    if (fit === "none" || fit === "scale-down") {
        const laid = media.offsetWidth ? box.width / media.offsetWidth : 1;
        scale = fit === "none" ? laid : Math.min(laid, across, down);
    }
    const width = own[0] * scale;
    const height = own[1] * scale;
    const [x = "50%", y = "50%"] = style.objectPosition.split(" ");
    const along = (value, free, laid) => value.endsWith("%") ? (free * parseFloat(value)) / 100 : (parseFloat(value) || 0) * laid;
    return new DOMRect(box.x + along(x, box.width - width, media.offsetWidth ? box.width / media.offsetWidth : 1), box.y + along(y, box.height - height, media.offsetHeight ? box.height / media.offsetHeight : 1), width, height);
}
const lenses = new Set();
let ticking = 0;
let frames = 0;
// Whether a canvas was read this frame.
let painted = false;
// A canvas the page draws afresh each frame, as WebGL's is, shows nothing
// until it's drawn that frame. So over a canvas the next tick is asked for
// only once this frame's callbacks have asked for theirs, in a task of its
// own: it then comes after them, whichever of them began first.
const LATER = -1;
let after;
function later() {
    if (!after) {
        after = new MessageChannel();
        after.port1.onmessage = () => {
            if (ticking === LATER)
                ticking = lenses.size ? requestAnimationFrame(tick) : 0;
        };
    }
    ticking = LATER;
    after.port2.postMessage(0);
}
function tick() {
    frames++;
    painted = false;
    const on = stage();
    if (on) {
        for (const lens of lenses)
            lens.draw(on, frames);
    }
    else {
        // The context was lost and no other is to be had.
        for (const lens of [...lenses])
            lens.bar(true);
        lenses.clear();
    }
    if (!lenses.size)
        ticking = 0;
    else if (painted && typeof MessageChannel !== "undefined")
        later();
    else
        ticking = requestAnimationFrame(tick);
}
const colours = new Map();
let swatch;
// A CSS colour as red, green, blue and alpha, each from 0 to 1.
function parse(colour) {
    let parsed = colours.get(colour);
    if (parsed)
        return parsed;
    if (swatch === undefined) {
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 1;
        swatch = canvas.getContext("2d", { willReadFrequently: true });
    }
    const pen = swatch;
    if (!pen)
        return [0, 0, 0, 0];
    pen.clearRect(0, 0, 1, 1);
    pen.fillStyle = "#0000";
    pen.fillStyle = colour;
    pen.fillRect(0, 0, 1, 1);
    const [r = 0, g = 0, b = 0, a = 0] = pen.getImageData(0, 0, 1, 1).data;
    parsed = [r / 255, g / 255, b / 255, a / 255];
    if (colours.size > 64)
        colours.clear();
    colours.set(colour, parsed);
    return parsed;
}
/** Whether glass over `source` draws all of itself: it's a picture, a video or a canvas, and there's WebGL 2. */
const drawsWhole = (source) => MEDIA.test(source.tagName) && !!stage();
exports.drawsWhole = drawsWhole;
/** Whether there's WebGL 2 to draw glass with at all. */
const drawsGlass = () => !!stage();
exports.drawsGlass = drawsGlass;
/** How wide the glass's bevel is, in px: `--lg-glass-depth` of half its shorter side when that's set. */
function bevel(style, shape, options) {
    const share = parseFloat(style.getPropertyValue("--lg-glass-depth"));
    return Number.isFinite(share) ? (Math.max(0, Math.min(1, share)) * Math.min(shape.width, shape.height)) / 2 : (0, lens_1.depthOf)(shape, options);
}
// A box the size of the lens with its corners, as a mask.
const hole = (shape) => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 ${shape.width} ${shape.height}' preserveAspectRatio='none'>${shape.exponent ? `<path d='${(0, lens_1.outline)(shape)}'/>` : `<rect width='${shape.width}' height='${shape.height}' rx='${shape.radius}'/>`}</svg>`)}")`;
/**
 * Makes `glass` a lens that draws its whole face, in a canvas kept inside
 * it, under everything else it holds: `media` bent, and over it the layers
 * of `optic`. It follows the glass and what's under it by itself, each
 * frame, so `update` does nothing.
 */
function createOpticLens(glass, media, options, optic = {}) {
    const { layers, replaces, tune, instead } = optic;
    let other = null;
    const layer = document.createElement("i");
    layer.className = "lg-drawn";
    layer.setAttribute("aria-hidden", "true");
    const canvas = document.createElement("canvas");
    const to = canvas.getContext("2d");
    layer.append(canvas);
    let source = media ? sources.get(media) : undefined;
    if (media && !source) {
        source = { media, texture: null, width: 0, height: 0, shows: undefined, frame: -1, version: 0, barred: false, lenses: new Set(), held: 0, again: new Set() };
        sources.set(media, source);
    }
    if (source && !source.held++) {
        clearTimeout(source.spare);
        source.unwatch?.();
        watch(source);
    }
    const from = source ?? null;
    // A lens that's lifted later, as a thumb is, has its stage and its picture made ready meanwhile, so its first
    // lift doesn't wait on either. Not for someone who's asked for less transparency, who is shown neither.
    const ready = (0, lens_1.whenIdle)(() => {
        if (gone || matchMedia("(prefers-reduced-transparency: reduce), (prefers-contrast: more)").matches)
            return;
        const on = stage();
        if (on && from && !from.texture && media instanceof HTMLImageElement)
            refresh(on, from, frames);
    });
    const boxes = new Float32Array(16);
    const rounds = new Float32Array(4);
    const curves = new Float32Array(4);
    const paints = new Float32Array(16);
    let active = false;
    let gone = false;
    let shape = null;
    let depth = 0;
    let bend = 0;
    let dispersion = 0;
    let blur = 0;
    let saturation = 1.5;
    let gain = 1;
    let zoom = 1;
    let last = "";
    let was = "";
    let cut = "";
    let masked = "";
    let style = null;
    let fit = null;
    const read = () => {
        style = getComputedStyle(glass);
        fit = media ? getComputedStyle(media) : null;
        shape = (0, lens_1.shapeOf)(glass, style);
        if (!shape)
            return;
        if (tune) {
            depth = (tune.depth * Math.min(shape.width, shape.height)) / 2;
            // Flat, it shows what's under it where it is, at its own size (see lens.ts).
            const bends = !(0, lens_1.flat)(glass);
            bend = bends ? tune.bend * depth : 0;
            ({ dispersion, blur } = tune);
            saturation = tune.saturate ?? 1.5;
            gain = 1;
            zoom = bends ? (tune.zoom ?? 1) : 1;
        }
        else {
            depth = bevel(style, shape, options);
            const tuned = (0, lens_1.tuning)(style, shape, options);
            // The strength is a share of the bevel's width, and pulls from half that far (see lens.ts).
            bend = (tuned.reach / Math.max((0, lens_1.depthOf)(shape, options), 0.001)) * depth * 0.5;
            dispersion = tuned.dispersion;
            const frost = parseFloat(style.getPropertyValue("--lg-blur"));
            blur = Number.isFinite(frost) ? frost : 3;
            ({ gain, saturation } = finishOf(style));
            const grown = parseFloat(style.getPropertyValue("--lg-glass-zoom"));
            zoom = Number.isFinite(grown) ? Math.max(0.25, Math.min(8, grown)) : 1;
        }
        cut = replaces ? hole(shape) : "";
        // Read again with nothing changed, as after each render, what's drawn still stands.
        const now = [shape.width, shape.height, shape.radius, shape.exponent ?? 2, depth, bend, dispersion, blur, saturation, gain, zoom].join("|");
        if (now === was)
            return;
        was = now;
        last = "";
        masked = "";
    };
    const show = (on) => {
        if (on) {
            if (layer.parentNode !== glass)
                glass.prepend(layer);
        }
        else {
            layer.remove();
            glass.removeAttribute("data-drawn");
        }
    };
    // The media has loaded something else, which may be readable: the lens draws again.
    const retry = () => {
        if (gone || !other)
            return;
        other.setActive(false);
        other.destroy();
        other = null;
        if (!active)
            return;
        active = false;
        lens.setActive(true);
    };
    const drawn = {
        bar(lost) {
            // With layers of its own to draw, the lens goes on drawing those.
            if (layers && !lost)
                return;
            show(false);
            if (replaces)
                (0, lens_1.mask)(replaces);
            masked = "";
            from?.lenses.delete(drawn);
            lenses.delete(drawn);
            if (other || !instead)
                return;
            other = instead();
            if (!lost)
                from?.again.add(retry);
            if (active)
                other.setActive(true);
        },
        draw(on, frame) {
            if (!to || !shape || !style)
                return;
            // Laid out at another size, as a menu's card is while it grows, it has
            // another shape: only glass scaled as it stands keeps the one it had.
            if (glass.offsetWidth !== shape.width || glass.offsetHeight !== shape.height) {
                read();
                if (!shape)
                    return;
            }
            const at = glass.getBoundingClientRect();
            if (!at.width || !at.height || at.bottom < 0 || at.right < 0 || at.top > innerHeight || at.left > innerWidth)
                return;
            // Hidden, as it is for someone who's asked for less transparency, it isn't drawn.
            if (layer.checkVisibility?.() === false)
                return;
            const density = Math.min(devicePixelRatio || 1, 2);
            let box = at;
            // A picture that can't be read is left out, as if there were none.
            const backing = from && !(from.barred && layers) ? from : null;
            if (backing && media && fit) {
                if (!refresh(on, backing, frame))
                    return;
                const own = natural(media);
                if (!own)
                    return;
                box = placed(media, own, fit);
                if (!box.width || !box.height)
                    return;
            }
            // React may have replaced everything in the glass.
            if (layer.parentNode !== glass)
                show(true);
            // Over media the drawing is solid, and covers what it replaces by itself.
            if (replaces && !backing) {
                const behind = replaces.getBoundingClientRect();
                const unit = replaces.offsetWidth ? behind.width / replaces.offsetWidth : 1;
                const position = `${((at.x - behind.x) / unit).toFixed(2)}px ${((at.y - behind.y) / unit).toFixed(2)}px, 0 0`;
                const size = `${(at.width / unit).toFixed(2)}px ${(at.height / unit).toFixed(2)}px, 100% 100%`;
                if (position + size !== masked) {
                    masked = position + size;
                    (0, lens_1.mask)(replaces, { image: `${cut}, linear-gradient(#000, #000)`, position, size });
                }
            }
            // Each layer's box, from the glass's corner, and its colour.
            let count = 0;
            for (const each of layers?.() ?? []) {
                if (count === 4)
                    break;
                const its = each.getBoundingClientRect();
                if (!its.width || !its.height)
                    continue;
                const look = getComputedStyle(each);
                const [r, g, b, a] = parse(look.backgroundColor);
                const alpha = a * (parseFloat(look.opacity) || 0);
                if (alpha <= 0)
                    continue;
                const grown = each.offsetWidth ? its.width / each.offsetWidth : 1;
                boxes.set([
                    (its.x + its.width / 2 - at.x) * density,
                    (its.y + its.height / 2 - at.y) * density,
                    (its.width / 2) * density,
                    (its.height / 2) * density,
                ], count * 4);
                const cornered = (0, lens_1.shapeOf)(each, look);
                rounds[count] = (cornered?.radius ?? 0) * grown * density;
                curves[count] = cornered?.exponent ?? 2;
                paints.set([r, g, b, alpha], count * 4);
                count++;
            }
            const tint = style.backgroundColor;
            const key = [
                (at.x - box.x).toFixed(2),
                (at.y - box.y).toFixed(2),
                at.width.toFixed(2),
                at.height.toFixed(2),
                box.width.toFixed(2),
                box.height.toFixed(2),
                density,
                depth,
                bend,
                dispersion,
                blur,
                tint,
                backing?.version,
                count,
                count ? boxes.subarray(0, count * 4).join() + rounds.subarray(0, count).join() + curves.subarray(0, count).join() + paints.subarray(0, count * 4).join() : "",
            ].join("|");
            if (key === last)
                return;
            last = key;
            const width = Math.round(at.width * density);
            const height = Math.round(at.height * density);
            const { gl, at: set } = on;
            // The stage is made anew to be made larger, which is slow: it's given
            // room to spare, so that glass growing frame by frame, as a pressed
            // one may, has it made anew once rather than every frame.
            const roomy = (side) => Math.ceil((side * 1.25) / 64) * 64;
            if (on.canvas.width < width)
                on.canvas.width = roomy(width);
            if (on.canvas.height < height)
                on.canvas.height = roomy(height);
            // The glass may be scaled, and everything about it with it.
            const scale = (Math.min(at.width, at.height) / Math.min(shape.width, shape.height)) * density;
            const round = Math.min(Math.max(shape.radius, depth), Math.min(shape.width, shape.height) / 2);
            gl.viewport(0, 0, width, height);
            gl.scissor(0, 0, width, height);
            gl.clearColor(0, 0, 0, 0);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.activeTexture(gl.TEXTURE0);
            gl.bindTexture(gl.TEXTURE_2D, backing?.texture ?? null);
            gl.uniform1f(set.backed, backing ? 1 : 0);
            gl.uniform1i(set.count, count);
            if (count) {
                gl.uniform4fv(set.boxes, boxes);
                gl.uniform1fv(set.rounds, rounds);
                gl.uniform1fv(set.curves, curves);
                gl.uniform4fv(set.paints, paints);
            }
            gl.uniform2f(set.size, width, height);
            gl.uniform1f(set.radius, shape.radius * scale);
            gl.uniform1f(set.curve, shape.exponent ?? 2);
            gl.uniform1f(set.turn, round * scale);
            gl.uniform1f(set.depth, depth * scale);
            gl.uniform1f(set.bend, bend * scale);
            gl.uniform1f(set.split, 0.2 * dispersion);
            gl.uniform1f(set.zoom, zoom);
            gl.uniform2f(set.origin, (at.x - box.x) * density, (at.y - box.y) * density);
            gl.uniform2f(set.span, box.width * density, box.height * density);
            // A Gaussian of this deviation is about as soft as a texel 2.5 deviations wide.
            const texels = from ? Math.max(from.width / (box.width * density), from.height / (box.height * density)) : 1;
            gl.uniform1f(set.finest, Math.log2(Math.max(texels, 1e-3)));
            gl.uniform1f(set.soft, Math.log2(Math.max(1, 2.5 * blur * scale)));
            gl.uniform1f(set.saturation, saturation);
            gl.uniform1f(set.gain, gain);
            gl.uniform3f(set.light, 1.5 * density, tune?.rim ?? 0, Math.max(1.5 * density, 0.07 * Math.min(width, height)));
            gl.uniform4f(set.tint, ...parse(tint));
            gl.drawArrays(gl.TRIANGLES, 0, 3);
            if (canvas.width !== width || canvas.height !== height) {
                canvas.width = width;
                canvas.height = height;
            }
            else
                to.clearRect(0, 0, width, height);
            // The stage draws from its bottom left.
            to.drawImage(on.canvas, 0, on.canvas.height - height, width, height, 0, 0, width, height);
            // Only now is there a face to show in place of the glass's own frost.
            if (!glass.hasAttribute("data-drawn"))
                glass.setAttribute("data-drawn", "whole");
        },
    };
    const lens = {
        setActive(next) {
            if (next === active)
                return;
            active = next;
            if (instead && !other && (layers ? !stage() : from?.barred)) {
                other = instead();
                if (stage())
                    from?.again.add(retry);
            }
            if (other)
                return other.setActive(next);
            if (active) {
                if ((from?.barred && !layers) || !stage())
                    return;
                read();
                show(true);
                from?.lenses.add(drawn);
                lenses.add(drawn);
                // Drawn now, not on the next frame: glass first seen, or just lifted, would be a frame without its bend.
                drawn.draw(stage(), frames);
                ticking || (ticking = requestAnimationFrame(tick));
            }
            else {
                show(false);
                if (replaces)
                    (0, lens_1.mask)(replaces);
                masked = "";
                from?.lenses.delete(drawn);
                lenses.delete(drawn);
            }
        },
        update(amount) {
            other?.update(amount);
        },
        refit() {
            if (other)
                other.refit();
            else if (active)
                read();
        },
        destroy() {
            if (gone)
                return;
            gone = true;
            ready();
            lens.setActive(false);
            other?.destroy();
            from?.again.delete(retry);
            if (!from || !media || --from.held > 0)
                return;
            from.spare = setTimeout(() => {
                if (from.held)
                    return;
                from.unwatch?.();
                if (from.texture && shared)
                    shared.gl.deleteTexture(from.texture);
                from.texture = null;
                if (sources.get(media) === from)
                    sources.delete(media);
            }, KEPT);
        },
    };
    return lens;
}

};
defs["./internal/press"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.stretches = void 0;
exports.usePress = usePress;
const react_1 = require("../react");
const lens_1 = require("./lens");
const refraction_1 = require("./refraction");
const spring_1 = require("./spring");
// A mouse press stays subtle.
const POINTER = { grow: 6, press: [417.6, 29.2], release: [230, 23.7] };
// A finger gets the iOS 26 glass button: it grows until its longer side is
// about 15pt bigger, and bounces back past its resting size on release.
const TOUCH = { grow: 15, press: [515, 27.3], release: [250, 11.8] };
const STEPS = 20;
/**
 * Whether a drag stretches pressed glass along its way, squashes it across
 * and pulls it after the pointer. `--lg-press-stretch: none` keeps it its
 * shape and where it is. Read off the glass as it's pressed, so it can be
 * set on the glass or on anything above it.
 */
const stretches = (el) => getComputedStyle(el).getPropertyValue("--lg-press-stretch").trim() !== "none";
exports.stretches = stretches;
/** A key's press shows for at least this long, in ms: Enter has done its work before the key is up. */
const HELD = 120;
/** `active` turns it off for glass that only sometimes answers a press. */
function usePress(ref, active = true) {
    (0, react_1.useEffect)(() => {
        const el = ref.current;
        if (!el || !active)
            return;
        const value = [1, 1, 0, 0];
        const paint = () => {
            el.style.scale = `${value[0]} ${value[1]}`;
            el.style.translate = `${value[2]}px ${value[3]}px`;
        };
        const springs = value.map((initial, i) => (0, spring_1.createSpring)(initial, ...POINTER.release, (next) => {
            value[i] = next;
            paint();
        }));
        let pointer = null;
        const target = (next, [stiffness, damping]) => {
            springs.forEach((spring, i) => {
                spring.tune(stiffness, damping);
                spring.set(next[i] ?? 0);
            });
        };
        const track = (event) => {
            if (!pointer)
                return;
            const { box, feel } = pointer;
            el.style.setProperty("--lg-x", `${((event.clientX - box.left) / box.width) * 100}%`);
            el.style.setProperty("--lg-y", `${((event.clientY - box.top) / box.height) * 100}%`);
            const { width, height } = box;
            const base = 1 + feel.grow / Math.max(width, height);
            const aspect = width / height;
            const dx = (event.clientX - pointer.x) / aspect;
            const dy = event.clientY - pointer.y;
            const length = Math.hypot(dx, dy);
            if (!length || !pointer.stretches)
                return target([base, base, 0, 0], feel.press);
            const nx = dx / length;
            const ny = dy / length;
            const rubber = 1 - 1 / (1 + length / height / (5 * aspect));
            const stretch = 1 + (6 / height) * rubber * Math.abs(Math.abs(nx) - Math.abs(ny));
            const horizontal = Math.abs(nx) > Math.abs(ny);
            target([
                base * (horizontal ? stretch : 1 / stretch),
                base * (horizontal ? 1 / stretch : stretch),
                nx * 8 * rubber,
                ny * 8 * rubber,
            ], feel.press);
        };
        const move = (event) => {
            if (event.pointerId === pointer?.id)
                track(event);
        };
        const end = (event) => {
            if (event && event.pointerId !== pointer?.id)
                return;
            const feel = pointer?.feel ?? POINTER;
            pointer = null;
            delete el.dataset.pressed;
            window.removeEventListener("pointermove", move);
            window.removeEventListener("pointerup", end);
            window.removeEventListener("pointercancel", end);
            target([1, 1, 0, 0], feel.release);
        };
        const down = (event) => {
            if (!event.isPrimary || event.button !== 0 || pointer || el.matches(":disabled, [aria-disabled='true']"))
                return;
            lift();
            pointer = {
                id: event.pointerId,
                x: event.clientX,
                y: event.clientY,
                box: el.getBoundingClientRect(),
                feel: event.pointerType === "mouse" ? POINTER : TOUCH,
                stretches: (0, exports.stretches)(el),
            };
            el.dataset.pressed = "";
            window.addEventListener("pointermove", move);
            window.addEventListener("pointerup", end);
            window.addEventListener("pointercancel", end);
            track(event);
        };
        // Enter and Space press a button as a pointer does: it lights up and
        // grows, from the middle of the button that has the focus.
        let key = null;
        const lift = () => {
            if (!key)
                return;
            clearTimeout(key.timer);
            delete key.at.dataset.pressed;
            key = null;
            window.removeEventListener("keyup", keyUp);
            if (pointer)
                return;
            delete el.dataset.pressed;
            target([1, 1, 0, 0], POINTER.release);
        };
        const keyUp = (event) => {
            if (!key || (event && event.key !== key.key))
                return;
            clearTimeout(key.timer);
            key.timer = window.setTimeout(lift, Math.max(0, HELD - (performance.now() - key.since)));
        };
        const keyDown = (event) => {
            if (event.repeat || key || pointer || event.metaKey || event.ctrlKey || event.altKey)
                return;
            if (event.key !== "Enter" && event.key !== " ")
                return;
            const at = event.target.closest("button, a[href], [role='button']");
            // Space scrolls the page from a link; only Enter follows it.
            if (!at || !el.contains(at) || at.matches(":disabled, [aria-disabled='true']") || (event.key === " " && at.tagName === "A"))
                return;
            const box = el.getBoundingClientRect();
            const middle = at.getBoundingClientRect();
            el.style.setProperty("--lg-x", `${((middle.left + middle.width / 2 - box.left) / box.width) * 100}%`);
            el.style.setProperty("--lg-y", `${((middle.top + middle.height / 2 - box.top) / box.height) * 100}%`);
            el.dataset.pressed = "";
            at.dataset.pressed = "";
            const grown = 1 + POINTER.grow / Math.max(box.width, box.height, 1);
            target([grown, grown, 0, 0], POINTER.press);
            key = { key: event.key, at, since: performance.now(), timer: 0 };
            window.addEventListener("keyup", keyUp);
        };
        const reset = () => {
            end();
            lift();
        };
        // A first press is drawn ahead on a copy, as a first lift is (see
        // segments.tsx): lit and grown as a press would have it, where it can't
        // be seen.
        let copy = null;
        let frame = 0;
        const call = () => {
            cancelAnimationFrame(frame);
            copy?.remove();
            copy = null;
        };
        const ready = (0, refraction_1.rehearsing)((done) => {
            if ((0, lens_1.quiet)() || pointer || el.matches(":disabled") || (0, lens_1.unseen)(el))
                return done();
            const { width, height } = el.getBoundingClientRect();
            const pulled = (0, exports.stretches)(el);
            copy = (0, lens_1.understudy)(el);
            copy.dataset.pressed = "";
            copy.style.setProperty("--lg-x", "50%");
            copy.style.setProperty("--lg-y", "50%");
            let step = 0;
            frame = requestAnimationFrame(function next() {
                if (!copy)
                    return;
                if (step === STEPS) {
                    call();
                    return done(true);
                }
                // Grown as a press grows it, then pulled as a drag pulls it.
                const amount = ++step / STEPS;
                const grown = 1 + (POINTER.grow / Math.max(width, height, 1)) * Math.min(1, 2 * amount);
                const pull = pulled ? Math.max(0, 2 * amount - 1) : 0;
                const stretch = 1 + (3 / Math.max(height, 1)) * pull;
                copy.style.scale = `${grown * stretch} ${grown / stretch}`;
                copy.style.translate = `${4.5 * pull}px 0px`;
                frame = requestAnimationFrame(next);
            });
        }, call, () => `press|${(0, refraction_1.kindOf)(el)}`, el);
        // A control that was disabled rehearses once it no longer is.
        const enabled = new MutationObserver(() => el.matches(":disabled") || ready.retry());
        enabled.observe(el, { attributeFilter: ["disabled"] });
        // As is one a fieldset around it had disabled.
        for (let set = el.closest("fieldset"); set; set = set.parentElement?.closest("fieldset") ?? null) {
            enabled.observe(set, { attributeFilter: ["disabled"] });
        }
        el.addEventListener("pointerdown", down);
        el.addEventListener("keydown", keyDown);
        // Pressed still when the focus leaves, it's let go: the key comes up somewhere else.
        el.addEventListener("focusout", keyUp);
        window.addEventListener("blur", reset);
        return () => {
            end();
            lift();
            ready();
            enabled.disconnect();
            springs.forEach((spring) => spring.stop());
            el.removeEventListener("pointerdown", down);
            el.removeEventListener("keydown", keyDown);
            el.removeEventListener("focusout", keyUp);
            window.removeEventListener("blur", reset);
            el.style.removeProperty("scale");
            el.style.removeProperty("translate");
        };
    }, [ref, active]);
}

};
defs["./internal/refraction"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.refractsBackdrop = exports.GLASS = void 0;
exports.rimMap = rimMap;
exports.alongRimMap = alongRimMap;
exports.onThemeChange = onThemeChange;
exports.findBackdrop = findBackdrop;
exports.onBackdropChange = onBackdropChange;
exports.glassUnder = glassUnder;
exports.useRefraction = useRefraction;
exports.refractSelection = refractSelection;
exports.kindOf = kindOf;
exports.rehearsing = rehearsing;
const react_1 = require("../react");
const layout_1 = require("./layout");
const lens_1 = require("./lens");
const drawn_1 = require("./drawn");
const optics_1 = require("./optics");
const svg_1 = require("./svg");
// Glass bends what's behind it as light does through a rounded bezel (see
// lens.ts): straight in from its rim, most at the very edge, through a band
// three tenths of its shorter side wide, 36px at most, reaching as far in
// again as the band is wide. --lg-glass-bend overrides that reach, as a share
// of the band's width, and --lg-glass-dispersion how far its colours split
// (0.6: red bends 12% further than blue). The light on its rim the glass
// paints over its own frost, as iOS does (below).
exports.GLASS = {
    strength: 2,
    strengthProperty: "--lg-glass-bend",
    dispersion: 0.6,
    dispersionProperty: "--lg-glass-dispersion",
    depth: 0.3,
    maxDepth: 36,
    dome: 0,
    splay: 1,
    relative: true,
    bezel: true,
    paintsLight: true,
};
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
// The light on glass's rim, as iOS 26.1 draws it on `.glassEffect()`,
// measured at 3x over flat grey: a line brightest at the very edge and gone
// 1.2px in, slightly bowed. A light from the top left lights the whole of
// the left side and top, and its reflection the right side and bottom; it
// fades out over the corners between, and is a little wider on the two
// corners it faces. Over 50% grey it lifts the glass 0.65 of the way to
// white on a light page and 0.3 on a dark one (0.13 over black). Part of
// that is the backdrop's own colour, which iOS lets through at the edge, so
// a rim of white alone reads harsher: --lg-rim-shine sets it at 0.3 on a
// light page and 0.13 on a dark one, iOS's white alone over black.
//
// Under the light it draws the glass's 0.5px --lg-edge line, which CSS would
// otherwise draw over it as an inset shadow (see styles.css).
const RIM_WIDTH = 1.22;
const EDGE_WIDTH = 0.5;
/** The rim's light, white, over its edge line, at `density` pixels to the px. */
function rimMap({ width, height, radius, exponent = 2 }, shine, density, edge = [0, 0, 0, 0]) {
    const columns = Math.max(1, Math.round(width * density));
    const rows = Math.max(1, Math.round(height * density));
    const data = new Uint8ClampedArray(columns * rows * 4);
    const halfWidth = width / 2;
    const halfHeight = height / 2;
    const corner = clamp(radius, 0, Math.min(halfWidth, halfHeight));
    const half = 0.5 / density;
    const at = { distance: 0, x: 0, y: 0 };
    // The rim is a band along the edge, and the map is asked for as its glass
    // is first seen: the middle of each row, further in than the band, is
    // passed over unmeasured. Clear of the corners' arcs a point is as deep as
    // its nearer side is far.
    const band = 2 * RIM_WIDTH + 2 / density;
    for (let row = 0; row < rows; row++) {
        const y = ((row + 0.5) / rows) * height - halfHeight;
        const down = halfHeight - Math.abs(y);
        const inner = down > band ? halfWidth - Math.max(band, down < corner ? corner : 0) : 0;
        const from = inner > 0 ? Math.ceil(((halfWidth - inner) / width) * columns) : columns;
        const to = columns - from;
        for (let column = 0; column < columns; column++) {
            if (column === from && to > from)
                column = to;
            const x = ((column + 0.5) / columns) * width - halfWidth;
            (0, lens_1.edgeOf)(x, y, halfWidth, halfHeight, corner, exponent, at);
            const depth = -at.distance;
            if (depth < -half || depth > 2 * RIM_WIDTH)
                continue;
            // The nearest edge's outward normal.
            const nx = Math.sign(x) * at.x;
            const ny = Math.sign(y) * at.y;
            // 1 along the lit sides, √2 on the corners they meet at, 0 on the others.
            const facing = Math.abs(nx + ny);
            const along = Math.max(0, depth) / (RIM_WIDTH * Math.sqrt(Math.max(1, facing)));
            // How much of the pixel the shape, and the edge line, cover.
            const cover = clamp((depth + half) * density, 0, 1);
            const lined = clamp((Math.min(EDGE_WIDTH, depth + half) - Math.max(0, depth - half)) * density, 0, 1);
            const light = along < 1 ? shine * Math.min(1, facing) ** 1.5 * (1 - along ** 1.5) * cover : 0;
            const line = edge[3] * lined * (1 - light);
            const alpha = light + line;
            if (alpha <= 0)
                continue;
            const i = (row * columns + column) * 4;
            for (let channel = 0; channel < 3; channel++)
                data[i + channel] = Math.round((255 * light + edge[channel] * line) / alpha);
            data[i + 3] = Math.round(255 * alpha);
        }
    }
    return { columns, rows, data };
}
// A CSS colour as sRGB and alpha, by the canvas's own parsing.
function parseColour(context, colour) {
    context.fillStyle = "#0000";
    context.fillStyle = colour;
    const value = String(context.fillStyle);
    if (value.startsWith("#")) {
        const [r, g, b] = [1, 3, 5].map((at) => parseInt(value.slice(at, at + 2), 16));
        return [r, g, b, 1];
    }
    const [r = 0, g = 0, b = 0, a = 1] = (value.match(/[\d.]+/g) ?? []).map(Number);
    return [r, g, b, a];
}
// The light on a rim lit along it (--lg-rim-lit: along), as macOS draws it on
// a field's `.glassEffect()`, measured at 1x over flat colours, light and
// dark. The top and bottom edges catch the light: a line brightest at the very
// edge and gone 1.2px in, with a soft glow inside it that is a fifth as bright
// 1.5px in and gone by 7px. Both fade out round a corner, and are gone where
// the edge stands upright; there the glass is shaded from outside instead,
// which styles.css draws as a shadow. --lg-rim-shine sets how bright the light is.
const GLOW = 0.31;
const GLOW_FALL = 2.1;
const GLOW_REACH = 7;
/** The light of a rim lit along its top and bottom, white, at `density` pixels to the px. */
function alongRimMap({ width, height, radius, exponent = 2 }, shine, density) {
    const columns = Math.max(1, Math.round(width * density));
    const rows = Math.max(1, Math.round(height * density));
    const data = new Uint8ClampedArray(columns * rows * 4);
    const halfWidth = width / 2;
    const halfHeight = height / 2;
    const corner = clamp(radius, 0, Math.min(halfWidth, halfHeight));
    const half = 0.5 / density;
    const at = { distance: 0, x: 0, y: 0 };
    // The light lies along the top and the bottom, and the map is asked for as
    // its glass is first seen: the rows between, further in than the light
    // reaches, are passed over unmeasured.
    const band = GLOW_REACH + 2 / density;
    for (let row = 0; row < rows; row++) {
        const y = ((row + 0.5) / rows) * height - halfHeight;
        if (halfHeight - Math.abs(y) > band)
            continue;
        for (let column = 0; column < columns; column++) {
            const x = ((column + 0.5) / columns) * width - halfWidth;
            (0, lens_1.edgeOf)(x, y, halfWidth, halfHeight, corner, exponent, at);
            const depth = -at.distance;
            if (depth < -half || depth > GLOW_REACH)
                continue;
            // How far the nearest edge's outward normal points up or down: 1 where
            // the edge lies flat, under the light, and 0 where it stands upright.
            const facing = at.y;
            if (facing <= 0)
                continue;
            const inside = Math.max(0, depth);
            const along = inside / RIM_WIDTH;
            const line = along < 1 ? 1 - along ** 1.5 : 0;
            const glow = GLOW * Math.exp(-inside / GLOW_FALL) * (1 - inside / GLOW_REACH);
            // Dimmed by how much of the pixel the shape covers.
            const alpha = shine * facing ** 3 * Math.max(line, glow) * clamp((depth + half) * density, 0, 1);
            if (alpha <= 0)
                continue;
            const i = (row * columns + column) * 4;
            data[i] = data[i + 1] = data[i + 2] = 255;
            data[i + 3] = Math.round(255 * alpha);
        }
    }
    return { columns, rows, data };
}
const rims = new Map();
let palette;
// The rim's picture for a shape, as a data URL: drawn once, and kept for the
// next glass of that shape.
function rimPicture(shape, shine, edge, density) {
    const key = [shape.width, shape.height, shape.radius, shape.exponent ?? 2, shine, edge ?? "along", density].join("|");
    let url = rims.get(key);
    if (!url) {
        const { columns, rows, data } = edge ? rimMap(shape, shine, density, edge) : alongRimMap(shape, shine, density);
        const canvas = document.createElement("canvas");
        canvas.width = columns;
        canvas.height = rows;
        const context = canvas.getContext("2d", { willReadFrequently: true });
        if (!context)
            return;
        const image = context.createImageData(columns, rows);
        image.data.set(data);
        context.putImageData(image, 0, 0);
        url = canvas.toDataURL();
        rims.set(key, url);
    }
    return url;
}
// How far past a corner's arc its piece of the tile runs, as far as a rim lit
// along it glows where that's further, and how much of the straight side
// between two corners is stretched to fill the rest, in px.
const PAST = 3;
const BETWEEN = 2;
// The rim of glass on its way from one size to another: the corners of a
// small tile, with its straight sides stretched between them. The rim is the
// same all along a straight side, so this is the rim it would have drawn
// whole, without drawing a picture the size of the glass for a size it has
// for one frame.
function slicedRim(shape, shine, edge, density) {
    const corner = clamp(shape.radius, 0, Math.min(shape.width, shape.height) / 2);
    const past = edge ? PAST : GLOW_REACH;
    const most = 2 * (corner + past) + BETWEEN;
    const wide = shape.width > most;
    const tall = shape.height > most;
    if (!wide && !tall)
        return rimPicture(shape, shine, edge, density);
    const tile = { ...shape, width: wide ? Math.ceil(most) : shape.width, height: tall ? Math.ceil(most) : shape.height, radius: corner };
    const picture = rimPicture(tile, shine, edge, density);
    if (!picture)
        return;
    // Along each axis: where each piece lies on the glass and its length, and where it starts on the tile and its length there.
    const along = (size, tiled, stretched) => {
        const end = stretched ? (tiled - BETWEEN) / 2 : size / 2;
        const pieces = [
            [0, end, 0, end],
            [size - end, end, tiled - end, end],
        ];
        if (stretched)
            pieces.push([end, size - 2 * end, end, BETWEEN]);
        return pieces;
    };
    let pieces = "";
    for (const [x, width, fromX, ofX] of along(shape.width, tile.width, wide)) {
        for (const [y, height, fromY, ofY] of along(shape.height, tile.height, tall)) {
            pieces += `<svg x='${x}' y='${y}' width='${width}' height='${height}' viewBox='${fromX} ${fromY} ${ofX} ${ofY}' preserveAspectRatio='none'><use href='#tile'/></svg>`;
        }
    }
    return ("data:image/svg+xml," +
        encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' width='${shape.width}' height='${shape.height}'>` +
            `<defs><image id='tile' width='${tile.width}' height='${tile.height}' preserveAspectRatio='none' href='${picture}'/></defs>${pieces}</svg>`));
}
// The pictures loaded for a rim to change to, kept so that a theme come back
// to finds its own still loaded, and the rim each glass is waiting to take.
const loaded = new Map();
const awaited = new WeakMap();
const KEPT = 96;
// Outside Chromium a picture not yet used is loaded after the frame it's set
// in, and a rim changed to one is gone until it has: every rim on the page,
// for a few frames of a new theme. There the glass keeps the rim it has until
// the new one is ready to be painted.
function swapRim(element, url) {
    const swap = () => {
        if (awaited.get(element) !== url)
            return;
        awaited.delete(element);
        if (element.hasAttribute("data-rim"))
            element.style.setProperty("--lg-rim", `url("${url}")`);
    };
    awaited.set(element, url);
    // The rim it has already, as glass no theme recolours: nothing to wait for.
    if (element.style.getPropertyValue("--lg-rim") === `url("${url}")`)
        return swap();
    let picture = loaded.get(url);
    // Kept by when each was last asked for: a page goes back to the theme it left.
    loaded.delete(url);
    loaded.set(url, (picture ?? (picture = Object.assign(new Image(), { src: url }))));
    if (loaded.size > KEPT)
        loaded.delete(loaded.keys().next().value);
    if (picture.complete)
        return swap();
    (picture.decode?.() ?? Promise.reject()).then(swap, swap);
}
// Sets the glass's --lg-rim for its size, corners and page, and marks it
// data-rim, as its rim now draws its edge line. `moving` is glass whose size
// is changing from frame to frame; `kept` is glass whose rim is only changing
// colour, which keeps the one it has until the next can be painted.
function paintRim(element, moving = false, kept = false) {
    const style = getComputedStyle(element);
    const shape = (0, lens_1.shapeOf)(element, style);
    palette ?? (palette = document.createElement("canvas").getContext("2d"));
    if (!shape || !palette)
        return;
    const tuned = parseFloat(style.getPropertyValue("--lg-rim-shine"));
    const shine = Number.isFinite(tuned) ? clamp(tuned, 0, 1) : 0.13;
    // A rim lit along it has its edge drawn outside it, by styles.css.
    const edge = style.getPropertyValue("--lg-rim-lit").trim() === "along" ? null : parseColour(palette, style.getPropertyValue("--lg-edge").trim() || "transparent");
    const density = Math.min(devicePixelRatio || 1, 3);
    const url = (moving ? slicedRim : rimPicture)(shape, shine, edge, density);
    if (!url)
        return;
    if (kept && element.hasAttribute("data-rim") && !(0, exports.refractsBackdrop)())
        return swapRim(element, url);
    awaited.delete(element);
    element.style.setProperty("--lg-rim", `url("${url}")`);
    element.setAttribute("data-rim", "");
}
// Glass that had no shape when its rim was to be painted, in a dialog yet to
// open or a panel yet to be shown, takes its rim as it's first laid out:
// left to when the page is next idle, it would be seen without one.
function rimless(element) {
    if (!element.hasAttribute("data-rim"))
        paintRim(element);
}
// What a theme recolours, of the properties that ease.
const PAINTED = /color$|^fill$|^stroke$|shadow$/;
const OURS = '[class^="lg-"], [class*=" lg-"]';
// Colours that ease on hover would ease into a new theme too, each in its own
// time, while the page around them changes at once. Whatever colour is easing
// in or under glass is taken to its end before the theme is painted; what's on
// the move is left to run.
function together() {
    for (const animation of document.getAnimations?.() ?? []) {
        const property = animation.transitionProperty;
        if (!property || !PAINTED.test(property))
            continue;
        const target = animation.effect?.target;
        if (target?.closest(OURS))
            animation.finish();
    }
}
// What to repaint when the page's theme changes, which no resize reports: a
// data-theme set anywhere, or the system's light or dark.
const repaints = new Set();
let unwatch;
function onThemeChange(repaint) {
    repaints.add(repaint);
    if (!unwatch) {
        const run = () => {
            together();
            repaints.forEach((each) => each());
        };
        const observer = new MutationObserver(run);
        observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"], subtree: true });
        const scheme = matchMedia("(prefers-color-scheme: dark)");
        scheme.addEventListener?.("change", run);
        unwatch = () => {
            observer.disconnect();
            scheme.removeEventListener?.("change", run);
        };
    }
    return () => {
        repaints.delete(repaint);
        if (repaints.size)
            return;
        unwatch?.();
        unwatch = undefined;
    };
}
// How long, in ms, glass may be fitted for ahead of a paint, in any one
// second: a page that comes in with more glass than that has the rest
// fitted once it's idle.
const SPARE = 100;
const BURST = 1000;
// How long glass keeps one size before it's taken to have stopped changing, in ms.
const STILL = 120;
let burst = -Infinity;
let spent = 0;
// Whether the glass comes in with a dialog, a popover, a menu or a list
// opening: its fitting would hold up the opening, which is in motion while
// the glass in it is fitted.
const arriving = (element) => !!element.closest("dialog, [popover], .lg-menu-card, .lg-combobox-card");
// Whether the glass is in the window.
function onScreen(element) {
    const box = element.getBoundingClientRect();
    return !(!box.width || !box.height || box.bottom <= 0 || box.right <= 0 || box.top >= innerHeight || box.left >= innerWidth);
}
// Fits the glass before it's first painted, where it's on screen and there's
// time for it: fitted only once the page is idle, it would be seen for a
// moment without its bend, and then gain it. Glass out of sight or past that
// time is fitted once the page is idle, as it is again whenever it changes size.
// `sized` is told of each size at once, before it's painted. With `resized`,
// glass already fitted is told of each new size the same way, and is fitted
// again only once its size has stopped changing: fitted on every frame of a
// panel sliding open, it would hold up the slide. `patient` glass that comes
// in with something opening waits the same way, as does any not yet fitted
// that changes size again: a list's glass grows out of its field, and a lens
// filtered for a size it's passing through would bend only that much of it.
// Glass drawn over marked content isn't: its lens is drawn at each size.
function refitting(element, fit, properties, sized, resized, patient = false, early = false) {
    let cancel;
    let fitted = false;
    let seen = false;
    const first = () => {
        fitted = true;
        fit();
    };
    const onceStill = (then) => {
        const still = setTimeout(() => {
            cancel = (0, lens_1.whenIdle)(then);
        }, STILL);
        cancel = () => clearTimeout(still);
    };
    const observer = new ResizeObserver(() => {
        sized?.();
        // Drawn glass already waiting keeps its turn: put off at each new size, a
        // card's wouldn't be drawn until it had opened, where idle time is only a wait.
        if (!fitted && seen && !patient)
            return;
        cancel?.();
        if (fitted && resized) {
            resized();
            return onceStill(fit);
        }
        const now = performance.now();
        if (now - burst > BURST) {
            burst = now;
            spent = 0;
        }
        const opening = !fitted && arriving(element);
        if (!fitted && (early || (!opening && spent < SPARE)) && onScreen(element)) {
            cancel = undefined;
            fitted = true;
            fit();
            spent += performance.now() - now;
            return;
        }
        if (!fitted && patient && (seen || opening))
            return onceStill(first);
        seen = true;
        cancel = (0, lens_1.whenIdle)(first);
    });
    observer.observe(element);
    return {
        refit: () => {
            if (fitted)
                fit();
        },
        stop: () => {
            cancel?.();
            observer.disconnect();
            for (const name of properties)
                element.style.removeProperty(name);
        },
    };
}
const NONE = { refit() { }, stop() { } };
/** Only Chromium applies SVG filters to the live backdrop. */
const refractsBackdrop = () => /Chrom(?:e|ium)\//.test(navigator.userAgent);
exports.refractsBackdrop = refractsBackdrop;
const MARK = "data-glisse-backdrop";
// What's seen of each content, measured once for all the glass asked in a frame.
let boxes = null;
// A text's parts between whatever `at` matches outside any brackets.
function parts(text, at) {
    const found = [];
    let depth = 0;
    let from = 0;
    for (let to = 0; to <= text.length; to++) {
        const next = text[to] ?? "";
        if (next === "(")
            depth++;
        else if (next === ")")
            depth--;
        else if (to < text.length && (depth || !at.test(next)))
            continue;
        else {
            if (to > from)
                found.push(text.slice(from, to));
            from = to + 1;
        }
    }
    return found;
}
// One length of a clip path in pixels: so many, a share of `whole`, a sum of such, or the least, most or bounded of them, one within another. Any other is not a number.
function measured(length = "", whole) {
    const terms = parts(length, /\s/);
    if (terms.length > 1) {
        let sum = 0;
        let sign = 1;
        for (const term of terms) {
            if (term === "+" || term === "-")
                sign = term === "-" ? -1 : 1;
            else
                sum += sign * measured(term, whole);
        }
        return sum;
    }
    const [, pick, among] = /^(calc|min|max|clamp|)\((.*)\)$/.exec(length) ?? [];
    if (among === undefined) {
        const [, value, unit] = /^(-?[\d.]+(?:e[+-]?\d+)?)(px|%)$/.exec(length) ?? [];
        return unit ? +value * (unit === "%" ? whole / 100 : 1) : NaN;
    }
    if (!pick || pick === "calc")
        return measured(among, whole);
    const [first = NaN, ...rest] = parts(among, /,/).map((each) => measured(each.trim(), whole));
    return pick === "clamp" ? Math.max(first, Math.min(rest[0] ?? NaN, rest[1] ?? NaN)) : Math[pick](first, ...rest);
}
// A clip path's lengths, a sum in brackets being one of them.
const lengths = (shape) => parts(shape, /[\s,]/);
// How far a clip path cuts into a box, so wide and so tall in its own pixels, from its top, right, bottom and left:
// an inset, or the box around a circle, an ellipse or a polygon. What can't be read of one (a path, a length in other terms) cuts nothing.
function insets(path, wide, tall) {
    const [, shape, within = ""] = /^(inset|circle|ellipse|polygon)\((.*)\)/.exec(path) ?? [];
    let cut = [];
    if (shape === "inset") {
        const [top = "0px", right = top, bottom = top, left = right] = lengths(within.split(/\s+round\s/)[0]);
        cut = [measured(top, tall), measured(right, wide), measured(bottom, tall), measured(left, wide)];
    }
    else if (shape === "polygon") {
        const points = lengths(within.replace(/^(?:nonzero|evenodd),/, ""));
        const xs = points.filter((_, index) => index % 2 === 0).map((x) => measured(x, wide));
        const ys = points.filter((_, index) => index % 2).map((y) => measured(y, tall));
        cut = [Math.min(...ys), wide - Math.max(...xs), tall - Math.max(...ys), Math.min(...xs)];
    }
    else if (shape) {
        const [radii = "", at = "50% 50%"] = within.split(/\s*\bat\s+/);
        const [x = NaN, y = NaN] = lengths(at).map((length, index) => measured(length, index ? tall : wide));
        const [rx = NaN, ry = rx] = shape === "circle"
            ? [measured(lengths(radii)[0], Math.hypot(wide, tall) / Math.SQRT2)]
            : lengths(radii).map((length, index) => measured(length, index ? tall : wide));
        cut = [y - ry, wide - x - rx, tall - y - ry, x - rx];
    }
    return [0, 1, 2, 3].map((side) => Math.max(0, cut[side]) || 0);
}
// Whether an element's sides are still the page's: not turned past halfway to its side, nor mirrored, by all that it and what holds it are turned and scaled by, taken together.
function upright(node) {
    let [a, b, c, d] = [1, 0, 0, 1];
    for (; node; node = node.parentElement) {
        const { transform = "", rotate = "", scale = "" } = getComputedStyle(node);
        const matrix = transform.slice(transform.indexOf("(") + 1).split(",").map(parseFloat);
        let [p = 1, q = 0, r = 0, s = 1] = transform.startsWith("matrix3d") ? [matrix[0], matrix[1], matrix[4], matrix[5]] : transform.startsWith("matrix") ? matrix : [];
        const [wide = 1, tall = wide] = scale.split(" ").map(parseFloat).filter(isFinite);
        [p, q, r, s] = [p * wide, q * tall, r * wide, s * tall];
        const [, by, unit] = /^(?:z |0 0 1 )?(-?[\d.]+(?:e[+-]?\d+)?)(deg|grad|rad|turn)$/.exec(rotate) ?? [];
        if (!unit && /\d*[1-9]/.test(rotate))
            return false;
        const angle = (+(by ?? 0) * Math.PI) / { deg: 180, grad: 200, rad: Math.PI, turn: 0.5 }[unit ?? "deg"];
        const [cos, sin] = [Math.cos(angle), Math.sin(angle)];
        [p, q, r, s] = [cos * p - sin * q, sin * p + cos * q, cos * r - sin * s, sin * r + cos * s];
        [a, b, c, d] = [p * a + r * b, q * a + s * b, p * c + r * d, q * c + s * d];
    }
    return a > Math.abs(b) && d > Math.abs(c);
}
// What an element shows of itself is its content alone: a picture, a film, a drawing.
const REPLACED = /^(img|video|canvas|svg)$/i;
// The part of an element that can be seen, cut down by its own clip path and by every ancestor that
// keeps its content to its box (a large image inside a small scroller shows only the scroller).
function visibleBox(element) {
    const kept = boxes?.get(element);
    if (kept)
        return kept;
    let { left, top, right, bottom } = element.getBoundingClientRect();
    // As far as the body: what's shown over the page from there, as a context menu's card, has the page's content behind it.
    for (let node = element; node && node !== document.documentElement; node = node.parentElement) {
        const style = getComputedStyle(node);
        const cut = style.clipPath && style.clipPath !== "none" ? style.clipPath : "";
        // Whatever keeps its content to its own box: a scroller, paint containment, a clip path.
        const kept = node === element ? "" : `${style.overflow} ${style.overflowX} ${style.overflowY} ${style.contain} ${style.contentVisibility}`;
        // Content kept from being drawn at all still has its place. A box so kept still draws itself, its background with it; a picture is nothing but its content.
        const undrawn = style.contentVisibility === "hidden" && (node !== element || REPLACED.test(node.tagName));
        if (!cut && !undrawn && !/hidden|clip|auto|scroll|paint|strict|content/.test(kept))
            continue;
        if (undrawn)
            right = left;
        const clip = node.getBoundingClientRect();
        // A clip path is measured in the element's own pixels, which a transform scales.
        const wide = node.offsetWidth || clip.width;
        const tall = node.offsetHeight || clip.height;
        let sides = insets(cut, wide, tall);
        // Turned or mirrored, its sides aren't where the page has them: it's taken whole.
        if (sides.some(Boolean) && !upright(node))
            sides = [0, 0, 0, 0];
        const [above, after, below, before] = sides.map((side, index) => side * ((index % 2 ? clip.width / wide : clip.height / tall) || 1));
        left = Math.max(left, clip.left + before);
        top = Math.max(top, clip.top + above);
        right = Math.min(right, clip.right - after);
        bottom = Math.min(bottom, clip.bottom - below);
    }
    const box = new DOMRect(left, top, Math.max(0, right - left), Math.max(0, bottom - top));
    boxes?.set(element, box);
    return box;
}
// Whether the glass stands within the visible part of the content. Glass that
// reaches past it has something else behind the rest of it, which the content
// can't stand in for: a panel over the edge of a picture would be the
// picture's edge, smeared to its own.
function standsWithin(box, candidate) {
    const other = visibleBox(candidate);
    const overlaps = other.left < box.right && other.right > box.left && other.top < box.bottom && other.bottom > box.top;
    // To a pixel: boxes laid out at fractions of one.
    return overlaps && other.left <= box.left + 1 && other.right >= box.right - 1 && other.top <= box.top + 1 && other.bottom >= box.bottom - 1;
}
// Glass growing to fill what holds it, as a context menu's out of a point,
// stands where it will once grown: content it would leave on the way isn't
// taken up for the few frames it has it, to be dropped in sight.
const extent = (element) => {
    const held = element.parentElement;
    return held?.hasAttribute("data-lg-extent") ? held : null;
};
function reach(element, box = element.getBoundingClientRect()) {
    const held = extent(element);
    if (!held)
        return box;
    const to = held.getBoundingClientRect();
    const left = Math.min(box.left, to.left);
    const top = Math.min(box.top, to.top);
    return new DOMRect(left, top, Math.max(box.right, to.right) - left, Math.max(box.bottom, to.bottom) - top);
}
/** The marked content behind the glass: the closest one whose visible part the glass stands within. */
function findBackdrop(element) {
    const box = reach(element);
    const behind = (candidate) => !candidate.contains(element) && !element.contains(candidate) && !(candidate instanceof SVGElement && candidate.ownerSVGElement) && standsWithin(box, candidate);
    // As far as the body: what's shown over the page from there, as a context menu's card, has the page's content behind it.
    for (let node = element.parentElement; node && node !== document.documentElement; node = node.parentElement) {
        const found = [...node.querySelectorAll(`[${MARK}]`)].find(behind);
        if (found)
            return found;
    }
    return null;
}
// Content can scroll out from under glass that stays, a bar fixed over a
// page and a picture going by, and either can be moved from under the other
// by the page's layout, which tells no one. Glass over marked content, or
// that has left some, is asked each frame if it still is.
const standing = new Set();
let asking = 0;
function ask() {
    boxes = new Map();
    for (const still of [...standing])
        still();
    boxes = null;
    // One asked may have stopped and begun again.
    cancelAnimationFrame(asking);
    asking = standing.size ? requestAnimationFrame(ask) : 0;
}
function onMoved(still) {
    standing.add(still);
    asking || (asking = requestAnimationFrame(ask));
    return () => {
        standing.delete(still);
        if (standing.size)
            return;
        cancelAnimationFrame(asking);
        asking = 0;
    };
}
// Marked content coming, going, or being marked: told once a frame, however
// much of the page changed. So is the bending being turned off or on (see
// flat, in lens.ts), which changes what glass has behind it to bend: nothing,
// or what's there. And changing size, which may bring it under glass
// that had none of it: told once it has stopped, as a page being resized
// changes the size of all of it on every frame.
const finders = new Set();
let watcher;
let sizes;
const sized = new Map();
let finding = 0;
let settling;
const marked = (nodes) => [...nodes].some((node) => node instanceof Element && (node.hasAttribute(MARK) || !!node.querySelector(`[${MARK}]`)));
// An SVG has no offset size.
const sizeOf = (content) => {
    if (content.offsetWidth !== undefined)
        return `${content.offsetWidth} ${content.offsetHeight}`;
    const { width, height } = content.getBoundingClientRect();
    return `${width} ${height}`;
};
const tell = () => {
    for (const find of [...finders])
        find();
};
function watchSizes() {
    for (const content of [...sized.keys()]) {
        if (content.isConnected && content.hasAttribute(MARK))
            continue;
        sizes.unobserve(content);
        sized.delete(content);
    }
    for (const content of document.querySelectorAll(`[${MARK}]`)) {
        if (sized.has(content) || (content instanceof SVGElement && content.ownerSVGElement))
            continue;
        sized.set(content, sizeOf(content));
        sizes.observe(content);
    }
}
function onBackdropChange(found) {
    if (!watcher) {
        watcher = new MutationObserver((records) => {
            if (finding || !records.some((record) => record.type === "attributes" || marked(record.addedNodes) || marked(record.removedNodes)))
                return;
            finding = requestAnimationFrame(() => {
                finding = 0;
                watchSizes();
                tell();
            });
        });
        watcher.observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: [MARK, lens_1.REFRACTION] });
        sizes = new ResizeObserver(() => {
            let changed = false;
            for (const [content, was] of sized) {
                const now = sizeOf(content);
                if (now === was)
                    continue;
                sized.set(content, now);
                changed = true;
            }
            if (!changed)
                return;
            clearTimeout(settling);
            settling = setTimeout(tell, STILL);
        });
        watchSizes();
    }
    finders.add(found);
    return () => {
        finders.delete(found);
        if (finders.size)
            return;
        watcher?.disconnect();
        watcher = undefined;
        sizes?.disconnect();
        sizes = undefined;
        sized.clear();
        cancelAnimationFrame(finding);
        clearTimeout(settling);
        finding = 0;
    };
}
// The lenses kept over marked content, by the content. Each frame, one lens
// over each piece of content places them all (see lens.ts), so the bend
// stays under every glass however it or the content moves.
const followed = new Map();
let following = 0;
function follow() {
    for (const lenses of followed.values())
        lenses.values().next().value?.update();
    following = followed.size ? requestAnimationFrame(follow) : 0;
}
// Makes the glass a lens over the marked content behind it, as a thumb is
// over its track: the content is filtered with the glass's map placed where
// the glass stands, and the glass frosts it as usual. WebKit, which filters
// too slowly for a lens to move, has the glass draw its own bent rim instead
// (see drawn.ts), which follows the glass by itself.
function bend(element, source) {
    const whole = (0, optics_1.drawsWhole)(source);
    const draws = whole || (0, drawn_1.drawsLens)();
    // A filtered lens is moved by hand, each frame its glass is on screen.
    const filter = () => {
        const made = (0, lens_1.createLens)(element, source, exports.GLASS);
        let lenses = followed.get(source);
        if (!lenses)
            followed.set(source, (lenses = new Set()));
        lenses.add(made);
        following || (following = requestAnimationFrame(follow));
        return {
            setActive: made.setActive,
            update: made.update,
            refit: made.refit,
            destroy() {
                const lenses = followed.get(source);
                lenses?.delete(made);
                if (lenses && !lenses.size)
                    followed.delete(source);
                made.destroy();
            },
        };
    };
    // A picture from another origin can't be read, and is bent as any other content is.
    const plain = () => ((0, drawn_1.drawsLens)() ? (0, drawn_1.createDrawnLens)(element, source, exports.GLASS) : filter());
    const lens = whole ? (0, optics_1.createOpticLens)(element, source, exports.GLASS, { instead: plain }) : plain();
    let started = false;
    // Glass that draws its face has it from the first frame it's seen in, an
    // opening's too: left to when the page is idle, as a filter's fitting is,
    // a card would come up frosted and change its material on the way.
    if (whole && element.offsetWidth) {
        started = true;
        lens.setActive(true);
    }
    const fitting = refitting(element, () => {
        paintRim(element);
        if (started)
            return lens.refit();
        started = true;
        lens.setActive(true);
    }, ["--lg-rim"], () => rimless(element), 
    // At each size on its way to another, as a menu's card growing over a
    // picture, its rim is that size's: the last one's would be stretched
    // over it, corners and all.
    () => paintRim(element, true));
    return {
        refit: fitting.refit,
        stop: () => {
            fitting.stop();
            lens.destroy();
        },
    };
}
// A browser bends what's behind glass a pixel at a time, every frame the
// glass or anything behind it moves: a frame's worth of work for a panel the
// size of a sheet, and for the sake of a rim that's a sliver of it. So glass
// above this area, in CSS pixels, frosts what's behind it and keeps its
// painted rim, but doesn't bend.
const VAST = 80000;
/**
 * Bends what's behind the element. Content marked `data-glisse-backdrop`
 * behind it is bent in every browser: filtered with the glass's lens placed
 * where the glass stands, or in WebKit drawn bent by the glass. Over anything else, Chromium filters the live
 * backdrop with the same lens, and other browsers keep the frost and the lit
 * rim. `selection` is the tab bar's lifted lens, whose own bend is below;
 * with `bendsBackdrop` false it only takes its rims, and bends its backdrop
 * itself.
 *
 * The glass reads its settings (--lg-glass-bend, --lg-glass-dispersion,
 * --lg-rim-shine) when it fits, and again each time it renders, so settings
 * set from React, on it or above it, take effect at once.
 *
 * Plain glass with `bendsBackdrop` false only frosts what's behind it, as
 * glass too large to bend does (see VAST), and as any glass does under
 * `data-glisse-refraction="off"` (see flat, in lens.ts).
 */
/**
 * The glass this stands on, if it's inside one. Glass on glass has the glass under it behind it, not the page: it's
 * a faint layer on that (see styles.css), as a control in a panel is on a Mac. What opens over the page from inside
 * glass, as a menu's card, isn't on it.
 */
function glassUnder(element) {
    for (let at = element.parentElement; at; at = at.parentElement) {
        if (at.classList.contains("lg-glass"))
            return at;
        if (at.hasAttribute("popover") || at.matches("dialog, .lg-menu-card, .lg-combobox-card, .lg-context-menu-card"))
            return null;
    }
    return null;
}
function useRefraction(ref, selection = false, bendsBackdrop = true) {
    const refit = (0, react_1.useRef)(null);
    // Its rim is painted before it's first seen. The rest of its fitting, the
    // costlier part, waits for the page to be idle: without this the glass
    // would show for a moment with no rim, and then gain one.
    (0, layout_1.useLayout)(() => {
        const element = ref.current;
        if (!element)
            return;
        if (selection)
            fitSelection(element, bendsBackdrop && (0, exports.refractsBackdrop)());
        else {
            element.toggleAttribute("data-within", !!glassUnder(element));
            paintRim(element);
        }
    }, [ref, selection, bendsBackdrop]);
    // In time for the first paint too: what watches its size is told of it before then.
    (0, layout_1.useLayout)(() => {
        const element = ref.current;
        if (!element)
            return;
        if (selection) {
            const stop = refractSelection(element, bendsBackdrop);
            // Fitted again after each render, as plain glass is: its corners may have been given another shape.
            refit.current = () => fitSelection(element, bendsBackdrop && (0, exports.refractsBackdrop)());
            return () => {
                refit.current = null;
                stop();
            };
        }
        // The size its lens was last drawn for.
        let across = 0;
        let down = 0;
        // What it grows to, where it's held in that (see reach): its lens is
        // drawn for it there from the start, to be grown into. Drawn for each
        // size on the way it would be drawn too often, and drawn only once it
        // had stopped, the glass would open frosted and then change.
        const whole = extent(element) ?? element;
        const over = (source) => source
            ? bend(element, source)
            : refitting(element, () => {
                paintRim(element);
                if (bendsBackdrop && !(0, lens_1.flat)(element) && (0, exports.refractsBackdrop)() && whole.offsetWidth * whole.offsetHeight <= VAST) {
                    (0, lens_1.fitBackdropLens)(element, exports.GLASS, whole);
                    across = whole.offsetWidth;
                    down = whole.offsetHeight;
                }
                else {
                    element.style.removeProperty("--lg-filter");
                    across = down = 0;
                }
            }, ["--lg-filter", "--lg-rim"], () => rimless(element), () => {
                paintRim(element, true);
                // A lens filters only as far as it was drawn: glass grown past
                // it would show what's behind the rest of it plain, not even
                // frosted. Until it's fitted again it only frosts.
                if (across && (element.offsetWidth > across + 1 || element.offsetHeight > down + 1)) {
                    element.style.removeProperty("--lg-filter");
                    across = down = 0;
                }
            }, true, whole !== element);
        // A dialog opened over another has that one behind it, not the page's picture.
        const behind = () => bendsBackdrop && !(0, lens_1.flat)(element) && !element.hasAttribute("data-within") && !element.closest("dialog[data-over]")
            ? findBackdrop(element)
            : null;
        let source = null;
        // Content it has left, which it may come to stand within again.
        let left = null;
        let fitting = NONE;
        // Let go of what was behind it, with nothing yet fitted in its place.
        let bare = false;
        let stopStanding;
        // Where it and the content were when last asked.
        let stood = [];
        const still = () => {
            const content = source ?? left;
            const box = reach(element);
            // What's seen of it: a scroller around it may close in while neither of them moves.
            const from = visibleBox(content);
            const now = [box.x, box.y, box.width, box.height, from.x, from.y, from.width, from.height];
            if (now.every((value, index) => value === stood[index]))
                return;
            stood = now;
            // Content it left that's no longer laid out isn't waited for: it's found again when it has a size.
            if (!source && !content.getClientRects().length)
                return void ((left = null), hold(null));
            if (standsWithin(box, content) !== !!source)
                find();
        };
        const hold = (next) => {
            if (source)
                grown.unobserve(source);
            left = next ? null : (source ?? left);
            // Not kept once it's gone from the page, nor by flat glass, which is told when it's to bend again.
            if (!left?.isConnected || (0, lens_1.flat)(element))
                left = null;
            source = next;
            if (source)
                grown.observe(source);
            stood = [];
            if (!(source ?? left))
                stopStanding = void stopStanding?.();
            else
                stopStanding ?? (stopStanding = onMoved(still));
        };
        // A page may swap what's behind its glass: a new picture's element in place of the last.
        const find = () => {
            const found = behind();
            if (found === source && !bare)
                return void (left && !left.isConnected && hold(source));
            bare = false;
            fitting.stop();
            hold(found);
            fitting = over(found);
            // Stopping took its rim with it, and the new fitting waits for the page
            // to be idle: painted again now, the glass isn't left without one.
            paintRim(element);
        };
        // Glass that grows past its content, as a menu's card opened by a
        // picture's edge, or whose content shrinks from under it, lets go of it.
        // And glass put in its place only after it was laid out, as a card at the
        // pointer, looks once more from there.
        const laid = element.getBoundingClientRect();
        let placed = false;
        let looking = 0;
        const grown = new ResizeObserver(() => {
            const box = element.getBoundingClientRect();
            const moved = !placed && !source && (box.left !== laid.left || box.top !== laid.top || box.width !== laid.width || box.height !== laid.height);
            // The first size it's told of may be the one it was laid out with, its place not yet given.
            if (moved)
                placed = true;
            // Let go of now, ahead of this frame's paint: a lens drawn once more
            // would show the content over what lies past its edge.
            if (source && !standsWithin(reach(element, box), source)) {
                fitting.stop();
                fitting = NONE;
                hold(null);
                bare = true;
                paintRim(element);
            }
            // Next frame: its new fitting watches its size too, which can't begin while sizes are being told.
            if (moved || bare) {
                cancelAnimationFrame(looking);
                looking = requestAnimationFrame(find);
            }
        });
        hold(behind());
        fitting = over(source);
        refit.current = () => fitting.refit();
        grown.observe(element);
        const stopWatching = onThemeChange(() => paintRim(element, false, true));
        // Turned flat, or back, it's fitted again even with nothing marked behind it: its own backdrop is what it bent.
        let level = (0, lens_1.flat)(element);
        const stopFinding = onBackdropChange(() => {
            find();
            if (level === (0, lens_1.flat)(element))
                return;
            level = !level;
            fitting.refit();
        });
        return () => {
            refit.current = null;
            grown.disconnect();
            cancelAnimationFrame(looking);
            stopWatching();
            stopFinding();
            stopStanding?.();
            fitting.stop();
            element.removeAttribute("data-rim");
        };
    }, [ref, selection, bendsBackdrop]);
    // After every render: cheap when nothing changed, as the maps are cached.
    (0, react_1.useEffect)(() => refit.current?.());
}
// A segmented control's lifted lens, on a light page, bends the track and the
// page behind it where the browser can: by Snell's law through a squircle rim
// (https://kube.io/blog/liquid-glass-css-svg/), pushed outwards, split into
// red, green and blue. Both its and the tab bar's lifted lenses take iOS's
// brighter rim from here; the tab bar bends its backdrop with the same lens
// as its labels (see segments.tsx).
const SELECTION_PROPERTIES = ["--lg-filter", "--lg-rim", "--lg-rim-bright"];
/**
 * Keeps a lifted selection's rims, and with `bendsBackdrop` its bend of what's
 * behind it, fitted to it as it grows. Returns a function that stops.
 */
function refractSelection(element, bendsBackdrop) {
    const properties = bendsBackdrop ? SELECTION_PROPERTIES : SELECTION_PROPERTIES.filter((name) => name !== "--lg-filter");
    const fit = () => fitSelection(element, bendsBackdrop && (0, exports.refractsBackdrop)());
    // Its rims are fitted as it's first laid out, as plain glass's is painted: it isn't seen without them.
    const fitting = refitting(element, fit, properties, () => element.style.getPropertyValue("--lg-rim") || fit());
    if (!bendsBackdrop)
        return fitting.stop;
    // Turned flat, or back, it's fitted again: what it bends with is taken from it, or given back.
    let level = (0, lens_1.flat)(element);
    const stopWatching = onBackdropChange(() => {
        if (level === (0, lens_1.flat)(element))
            return;
        level = !level;
        fitting.refit();
    });
    return () => {
        stopWatching();
        fitting.stop();
    };
}
const selections = new Map();
function profile(bezel, thickness) {
    const samples = new Float32Array(128);
    let maximum = 0;
    for (let i = 0; i < samples.length; i++) {
        const t = Math.max(0.001, i / (samples.length - 1));
        const surface = (1 - (1 - t) ** 4) ** 0.25;
        const incident = Math.atan((1 - t) ** 3 / surface ** 3);
        const refracted = Math.asin(Math.sin(incident) / 1.5);
        samples[i] = Math.tan(incident - refracted) * (thickness + surface * bezel);
        maximum = Math.max(maximum, samples[i]);
    }
    return { samples, maximum };
}
function selectionMaps({ width, height, radius, exponent = 2 }) {
    const density = Math.min(devicePixelRatio || 1, 2);
    const bezel = clamp(Math.min(width, height) * 0.12, 4, 10);
    const thickness = clamp(Math.min(width, height) * 0.2, 8, 24);
    const { samples, maximum } = profile(bezel, thickness);
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil(width * density);
    canvas.height = Math.ceil(height * density);
    const context = canvas.getContext("2d", { willReadFrequently: true });
    const field = context.createImageData(canvas.width, canvas.height);
    const shine = context.createImageData(canvas.width, canvas.height);
    const bright = context.createImageData(canvas.width, canvas.height);
    const at = { distance: 0, x: 0, y: 0 };
    for (let y = 0; y < canvas.height; y++) {
        for (let x = 0; x < canvas.width; x++) {
            const px = ((x + 0.5) * width) / canvas.width - width / 2;
            const py = ((y + 0.5) * height) / canvas.height - height / 2;
            // How far in from the edge, and the way the edge faces there.
            (0, lens_1.edgeOf)(px, py, width / 2, height / 2, radius, exponent, at);
            const distance = -at.distance;
            const nx = at.x * Math.sign(px);
            const ny = at.y * Math.sign(py);
            let shift = 0;
            if (distance >= 0 && distance < bezel) {
                const sample = (distance / bezel) * (samples.length - 1);
                const lower = Math.floor(sample);
                const a = samples[lower];
                const b = samples[Math.min(lower + 1, samples.length - 1)];
                shift = a + (b - a) * (sample - lower);
            }
            const i = (y * canvas.width + x) * 4;
            field.data[i] = Math.round(127.5 + ((nx * shift) / maximum) * 127.5);
            field.data[i + 1] = Math.round(127.5 + ((ny * shift) / maximum) * 127.5);
            field.data[i + 2] = 128;
            field.data[i + 3] = 255;
            const light = -(nx + ny) * Math.SQRT1_2;
            const glint = Math.max(light, 0) ** 3;
            const reflected = Math.max(-light, 0) ** 3;
            shine.data[i] = shine.data[i + 1] = shine.data[i + 2] = 255;
            let alpha = 0;
            if (distance >= 0) {
                const bands = [0.18, 0.42, 0.66].map((centre) => Math.exp(-(((distance - centre) / 0.22) ** 2)));
                const peak = Math.max(...bands);
                alpha = peak * (0.06 + 0.8 * glint + 0.35 * reflected) * 0.85;
                for (let channel = 0; channel < 3; channel++) {
                    shine.data[i + channel] = Math.round(255 * (0.65 + 0.35 * (peak ? bands[channel] / peak : 0)));
                }
                // On a light page, iOS 26.1's held lens, measured: a white line about
                // 1.2px wide just inside its edge, lifting what's behind it 60-70% of
                // the way to white on every side, most where the light falls. Drawn
                // for the lens at rest, which a hold enlarges by about 1.3.
                const wide = [0.4, 0.5, 0.6].map((centre) => Math.exp(-(((distance - centre) / 0.4) ** 2)));
                const top = Math.max(...wide);
                for (let channel = 0; channel < 3; channel++) {
                    bright.data[i + channel] = Math.round(255 * (0.85 + 0.15 * (top ? wide[channel] / top : 0)));
                }
                bright.data[i + 3] = Math.round(clamp(top * (0.55 + 0.3 * glint + 0.15 * reflected), 0, 1) * 255);
            }
            shine.data[i + 3] = Math.round(clamp(alpha, 0, 1) * 255);
        }
    }
    context.putImageData(field, 0, 0);
    const displacement = canvas.toDataURL();
    context.putImageData(shine, 0, 0);
    const highlight = canvas.toDataURL();
    context.putImageData(bright, 0, 0);
    const brightHighlight = canvas.toDataURL();
    return { displacement, highlight, brightHighlight, scale: maximum * 2 };
}
// The filter only bends the rim. The rim highlight is applied in CSS, which
// Chromium positions correctly when it repaints part of the glass.
function selectionLens(shape) {
    const { width, height } = shape;
    const key = [width, height, shape.radius, shape.exponent ?? 2].join("-");
    const cached = selections.get(key);
    if (cached)
        return cached;
    const { displacement, highlight, brightHighlight, scale } = selectionMaps(shape);
    const id = `glisse-selection-${selections.size}`;
    const box = { x: 0, y: 0, width, height };
    const filter = (0, svg_1.svg)("filter", {
        id,
        ...box,
        filterUnits: "userSpaceOnUse",
        primitiveUnits: "userSpaceOnUse",
        "color-interpolation-filters": "sRGB",
    });
    filter.append((0, svg_1.svg)("feImage", { href: displacement, ...box, preserveAspectRatio: "none", result: "field" }));
    const channels = [
        ["r", 1.035, "1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0"],
        ["g", 1, "0 0 0 0 0 0 1 0 0 0 0 0 0 0 0 0 0 0 1 0"],
        ["b", 0.965, "0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 0 1 0"],
    ];
    for (const [name, factor, values] of channels) {
        filter.append((0, svg_1.svg)("feDisplacementMap", {
            in: "SourceGraphic",
            in2: "field",
            scale: scale * factor,
            xChannelSelector: "R",
            yChannelSelector: "G",
            result: `${name}-ray`,
        }), (0, svg_1.svg)("feColorMatrix", { in: `${name}-ray`, type: "matrix", values, result: name }));
    }
    filter.append((0, svg_1.svg)("feComposite", { in: "r", in2: "g", operator: "arithmetic", k2: 1, k3: 1, result: "rg" }), (0, svg_1.svg)("feComposite", { in: "rg", in2: "b", operator: "arithmetic", k2: 1, k3: 1 }));
    (0, svg_1.container)().append(filter);
    const result = { filter: `url("#${id}")`, rim: `url("${highlight}")`, brightRim: `url("${brightHighlight}")` };
    selections.set(key, result);
    return result;
}
function fitSelection(element, filtered) {
    const shape = (0, lens_1.shapeOf)(element);
    if (!shape)
        return;
    const { filter, rim, brightRim } = selectionLens(shape);
    if (filtered && (0, lens_1.flat)(element))
        element.style.removeProperty("--lg-filter");
    else if (filtered)
        element.style.setProperty("--lg-filter", filter);
    element.style.setProperty("--lg-rim", rim);
    element.style.setProperty("--lg-rim-bright", brightRim);
}
// Rehearsals take turns, one control's at a time, so a page of controls
// doesn't draw them all in the same frames.
const line = [];
let turn = null;
const pass = (from) => {
    if (turn !== from)
        return;
    turn = null;
    line.shift()?.();
};
// How long what's behind must hold still before it's rehearsed over again;
// doubled, up to SETTLED, each time it changes again after that.
const SETTLE = 300;
const SETTLED = 2400;
// What a browser readies for one control's first lift serves every control
// like it, so of the controls of one kind on a page only one rehearses: the
// kinds rehearsed, and how many controls on the page each stands for.
const rehearsed = new Map();
const marks = new WeakMap();
let marking = 0;
/**
 * The kind of control `control` is to rehearse as: those of one class and
 * theme, with a lens as tall as `lens`, scaled alike by the page, over the
 * same marked backdrop, are drawn alike.
 */
function kindOf(control, lens = control) {
    const behind = findBackdrop(control);
    if (behind && !marks.has(behind))
        marks.set(behind, ++marking);
    const box = control.getBoundingClientRect();
    // To a tenth: a width laid out at a fraction of a pixel is a hundredth off its drawn one.
    const scaled = (drawn, laid) => (laid ? (drawn / laid).toFixed(1) : "1.0");
    return [
        control.className,
        control.dataset.variant ?? "",
        "destructive" in control.dataset ? "destructive" : "",
        "tint" in control.dataset ? control.style.getPropertyValue("--lg-tint") : "",
        control.closest("[data-theme]")?.dataset.theme ?? "",
        Math.round(lens.getBoundingClientRect().height),
        scaled(box.width, control.offsetWidth),
        scaled(box.height, control.offsetHeight),
        behind ? marks.get(behind) : 0,
    ].join("|");
}
/**
 * Runs a rehearsal of a first lift while the page is idle (see segments.tsx),
 * and again once what the lift is drawn over has changed and settled: the
 * backdrop, the page's theme, or a hidden page being shown. `run` calls its
 * argument when it's done, with whether it drew anything; `end` calls off one
 * under way, and is also called when none is: it must do nothing then. It's
 * left out while another control of the same `kind` has rehearsed. Given the
 * `control`, one that wasn't laid out then is tried again once it is.
 */
function rehearsing(run, end, kind, control) {
    let cancel = () => { };
    let wait = 0;
    let settle = SETTLE;
    let changed = -Infinity;
    let settling = false;
    let stood = null;
    let running = false;
    const stand = (of) => {
        stood = of;
        rehearsed.set(of, (rehearsed.get(of) ?? 0) + 1);
    };
    const leave = () => {
        if (stood === null)
            return;
        const left = rehearsed.get(stood) - 1;
        if (left)
            rehearsed.set(stood, left);
        else
            rehearsed.delete(stood);
        stood = null;
    };
    const go = () => {
        turn = go;
        cancel = (0, lens_1.whenCalm)(() => {
            const of = kind();
            if (rehearsed.has(of)) {
                stand(of);
                return pass(go);
            }
            running = true;
            run((drew) => {
                running = false;
                if (drew)
                    stand(of);
                pass(go);
            });
        });
    };
    const queue = () => {
        settling = false;
        if (turn)
            line.push(go);
        else
            go();
    };
    const off = () => {
        running = false;
        clearTimeout(wait);
        cancel();
        end();
        const at = line.indexOf(go);
        if (at >= 0)
            line.splice(at, 1);
        pass(go);
    };
    const again = () => {
        off();
        leave();
        const now = performance.now();
        if (!settling)
            settle = now - changed > 4 * SETTLED ? SETTLE : Math.min(settle * 2, SETTLED);
        changed = now;
        settling = true;
        wait = window.setTimeout(queue, settle);
    };
    const shown = () => document.hidden || again();
    document.addEventListener("visibilitychange", shown);
    // One under way as a press begins is called off and waits its turn again:
    // it would be drawn through the start of whatever the press drags.
    const pressed = () => {
        if (!running)
            return;
        off();
        queue();
    };
    const stops = [onBackdropChange(again), onThemeChange(again), (0, lens_1.onPress)(pressed)];
    queue();
    let stopped = false;
    const stop = () => {
        stopped = true;
        off();
        leave();
        document.removeEventListener("visibilitychange", shown);
        stops.forEach((stop) => stop());
    };
    const retry = () => {
        if (stopped || stood !== null || settling || turn === go || line.includes(go))
            return;
        queue();
    };
    // A control that wasn't laid out when its turn came, as in a panel that
    // isn't shown yet, rehearses once it is.
    if (control && typeof ResizeObserver !== "undefined") {
        let was = !(0, lens_1.unseen)(control);
        const laid = new ResizeObserver(() => {
            const now = !(0, lens_1.unseen)(control);
            if (now && !was)
                retry();
            was = now;
        });
        laid.observe(control);
        stops.push(() => laid.disconnect());
    }
    return Object.assign(stop, { retry });
}

};
defs["./internal/spring"]=function(module){module.exports=SpringModule;
};
defs["./internal/svg"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.svg = svg;
exports.container = container;
const SVG = "http://www.w3.org/2000/svg";
let defs;
function svg(name, attributes) {
    const element = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attributes))
        element.setAttribute(key, String(value));
    return element;
}
/** The page's one hidden `<defs>`, where every filter lives. */
function container() {
    if (defs?.isConnected)
        return defs;
    const root = svg("svg", { width: 0, height: 0, "aria-hidden": "true" });
    root.style.cssText = "position:absolute;pointer-events:none";
    defs = svg("defs", {});
    root.append(defs);
    document.body.append(root);
    return defs;
}

};
defs["./react"]=function(module,exports,require){"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.useLayoutEffect = void 0;
exports.useRef = useRef;
exports.useEffect = useEffect;
exports.useCallback = useCallback;
exports.useState = useState;
exports.mountHooks = mountHooks;
let frame = null;
function useRef(v) { return { current: v }; }
function useEffect(fn, _deps) { frame.effects.push(fn); }
exports.useLayoutEffect = useEffect;
function useCallback(f) { return f; }
function useState(v) { return [v, () => { }]; }
function mountHooks(fn) {
    const f = { effects: [] };
    frame = f;
    fn();
    frame = null;
    const cleanups = f.effects.map((e) => e()).filter(Boolean);
    return () => cleanups.forEach((c) => c());
}

};
return req('./x','./entry');})();
export default Glisse;
