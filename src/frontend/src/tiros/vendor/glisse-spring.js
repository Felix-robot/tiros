/* Glisse's spring integrator alone (src/internal/spring.ts of https://github.com/0kzh/glisse, MIT License,
   Copyright (c) 2026 Kelvin Zhang), taken unchanged from vendor/glisse.js so the app's motion doesn't have to load
   the whole glass renderer up front.
   vendor/glisse.js uses this same module, so the glass sees the app's springs (it waits while one moves). */
/* eslint-disable */
// @ts-nocheck
const exports = {};
Object.defineProperty(exports, "__esModule", { value: true });
exports.springing = void 0;
exports.within = within;
exports.prefersReducedMotion = prefersReducedMotion;
exports.createSpring = createSpring;
const moving = new Set();
// When a spring last moved or was set moving. One that's had no frame
// since, as on a page that isn't shown, isn't moving anything.
let stirred = -Infinity;
/** Whether any spring is in flight: something on the page is moving. */
const springing = () => moving.size > 0 && within(stirred, 250);
exports.springing = springing;
/** Whether `since`, a time by the clock, was less than `span` milliseconds ago. A clock set back counts as long ago. */
function within(since, span) {
    const ago = Date.now() - since;
    return ago >= 0 && ago < span;
}
let frame = 0;
let last = 0;
function advance(s, dt) {
    const x = s.value - s.target;
    const v = s.velocity;
    const half = s.damping / 2;
    const discriminant = half * half - s.stiffness;
    if (Math.abs(discriminant) < 1e-4) {
        const decay = Math.exp(-half * dt);
        const b = v + half * x;
        s.value = s.target + decay * (x + b * dt);
        s.velocity = decay * (v - half * b * dt);
    }
    else if (discriminant > 0) {
        const root = Math.sqrt(discriminant);
        const r1 = -half + root;
        const r2 = -half - root;
        const a = (v - r2 * x) / (r1 - r2);
        const b = x - a;
        s.value = s.target + a * Math.exp(r1 * dt) + b * Math.exp(r2 * dt);
        s.velocity = a * r1 * Math.exp(r1 * dt) + b * r2 * Math.exp(r2 * dt);
    }
    else {
        const omega = Math.sqrt(-discriminant);
        const decay = Math.exp(-half * dt);
        const cos = Math.cos(omega * dt);
        const sin = Math.sin(omega * dt);
        s.value = s.target + decay * (x * cos + ((v + half * x) / omega) * sin);
        s.velocity = decay * (v * cos - ((half * v + s.stiffness * x) / omega) * sin);
    }
}
function tick(time) {
    frame = 0;
    stirred = Date.now();
    const dt = Math.min(0.1, Math.max(0, (time - last) / 1000));
    last = time;
    for (const s of moving) {
        advance(s, dt);
        if (Math.abs(s.value - s.target) < 1e-4 && Math.abs(s.velocity) < 1e-3) {
            s.value = s.target;
            s.velocity = 0;
            moving.delete(s);
        }
        s.paint(s.value);
    }
    if (moving.size)
        frame = requestAnimationFrame(tick);
}
function prefersReducedMotion() {
    return matchMedia("(prefers-reduced-motion: reduce)").matches;
}
function createSpring(value, stiffness, damping, paint) {
    const s = { value, target: value, velocity: 0, stiffness, damping, paint };
    return {
        paint: () => paint(s.value),
        set(target, instant = false, velocity) {
            s.target = target;
            if (velocity !== undefined)
                s.velocity = velocity;
            if (instant || document.hidden || prefersReducedMotion()) {
                s.value = target;
                s.velocity = 0;
                moving.delete(s);
                paint(target);
                return;
            }
            moving.add(s);
            stirred = Date.now();
            if (!frame) {
                // Measure from the start of the current frame, so the next one
                // already shows a frame's worth of motion.
                last = Number(document.timeline?.currentTime ?? performance.now());
                frame = requestAnimationFrame(tick);
            }
        },
        tune(nextStiffness, nextDamping) {
            s.stiffness = nextStiffness;
            s.damping = nextDamping;
        },
        stop: () => {
            moving.delete(s);
        },
    };
}


export { createSpring, prefersReducedMotion, springing, within }
