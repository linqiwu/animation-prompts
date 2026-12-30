// A–G 参考实现共用的小工具函数
const SANS = '"Noto Sans SC", "PingFang SC", sans-serif';
const MONO = '"IBM Plex Mono", ui-monospace, monospace';
const TAU = Math.PI * 2;
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const lerp = (a, b, t) => a + (b - a) * t;
const ss = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
const eOut = t => 1 - Math.pow(1 - clamp(t, 0, 1), 3);
const eBack = t => { t = clamp(t, 0, 1); const c = 1.70158; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };
const eIn = t => { t = clamp(t, 0, 1); return t * t; };
const eInOut = x => { x = clamp(x, 0, 1); return x < .5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2; };
const cl = x => x < 0 ? 0 : x > 1 ? 1 : x;
const easeOutStrong = t => 1 - Math.pow(1 - clamp(t, 0, 1), 5);
// move/hold 节奏：窗口内返回缓动进度，t<=t0 返回 0、t>=t1 返回 1（hold 段自动静止）
function prog(t, t0, t1, ease) { if (t <= t0) return 0; if (t >= t1) return 1; return (ease || eOut)((t - t0) / (t1 - t0)); }
// 段表分发：SEGS 每项 { kind:'move'|'hold', t0, t1, draw(t, seg) }
function segAt(segs, t) { let seg = segs[0]; for (let i = 0; i < segs.length; i++) if (t >= segs[i].t0) seg = segs[i]; return seg; }
function runSegs(t, segs) { const seg = segAt(segs, t); if (seg && typeof seg.draw === 'function') seg.draw(t, seg); }
function isHold(segs, t) { for (let i = 0; i < segs.length; i++) { const s = segs[i]; if (t >= s.t0 && t < s.t1 && s.kind === 'hold') return true; } return false; }
function mulberry32(a) { return function () { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
function rng(seed) { let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
const nz = (x, y, t) => Math.sin(x * 1.7 + t) * Math.cos(y * 1.3 - t * 0.7) + Math.sin((x + y) * 0.9 + t * 0.5) * 0.5 + Math.cos(x * 0.6 - y * 1.1 - t * 0.3) * 0.35;
const hex = (h, a = 1) => { const n = parseInt(h.slice(1), 16); return `rgba(${n >> 16 & 255},${n >> 8 & 255},${n & 255},${a})`; };
const toRGB = h => h[0] === '#' ? (n => [n >> 16 & 255, n >> 8 & 255, n & 255])(parseInt(h.slice(1), 16)) : h.match(/[\d.]+/g).slice(0, 3).map(Number);
const mixHex = (h1, h2, t) => { const a = toRGB(h1), b = toRGB(h2), c = k => Math.round(lerp(a[k], b[k], t)); return `rgb(${c(0)},${c(1)},${c(2)})`; };
const lerpColor = (h1, h2, p) => { if (h1 === h2) return h1; const a = toRGB(h1), b = toRGB(h2); const hx = v => Math.round(v).toString(16).padStart(2, '0'); return '#' + hx(lerp(a[0], b[0], p)) + hx(lerp(a[1], b[1], p)) + hx(lerp(a[2], b[2], p)); };
// 用文字实测宽度换算字号，让文字墨迹撑满 maxW × maxH（maxH 按字高约为字号的 0.74 估算）
function fitFontSize(ctx, str, maxW, maxH, weight, family) { ctx.save(); ctx.font = (weight || 900) + ' 100px ' + (family || SANS); const w0 = ctx.measureText(str).width || 100; ctx.restore(); return Math.min(maxW / w0 * 100, maxH / 0.74); }
function vgrad(ctx, h, c1, c2) { const g = ctx.createLinearGradient(0, 0, 0, h); g.addColorStop(0, c1); g.addColorStop(1, c2); return g; }
function glowDot(ctx, x, y, r, col, a) { const g = ctx.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, hex(col, a)); g.addColorStop(1, hex(col, 0)); ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fill(); }
function offscreen(w, h, dpr) { const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w * dpr)); c.height = Math.max(1, Math.round(h * dpr)); const x = c.getContext('2d'); x.setTransform(dpr, 0, 0, dpr, 0, 0); return [c, x]; }
function paperTex(w, h, dpr, base, seed) {
  const [c, x] = offscreen(w, h, dpr); const r = rng(seed);
  x.fillStyle = base; x.fillRect(0, 0, w, h);
  for (let i = 0; i < w * h / 40; i++) { x.fillStyle = r() < .5 ? 'rgba(0,0,0,.035)' : 'rgba(255,255,255,.05)'; x.fillRect(r() * w, r() * h, 1, 1); }
  x.strokeStyle = 'rgba(90,70,40,.05)'; x.lineWidth = .6;
  for (let i = 0; i < w * h / 900; i++) { const px = r() * w, py = r() * h, a = r() * TAU, l = 4 + r() * 14; x.beginPath(); x.moveTo(px, py); x.lineTo(px + Math.cos(a) * l, py + Math.sin(a) * l); x.stroke(); }
  return c;
}
