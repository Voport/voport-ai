/**
 * VoPort Brand Loading Animation (Finalized v3 — Vector + 8-Bit Retro Pixel Mode)
 *
 * Zero-dependency SVG + requestAnimationFrame component built directly on the
 * official VoPort icon geometry (5 rounded voice bars + paper airplane).
 *
 * Modes:
 * - "vector" (default): Smooth 60fps Q-elastic vector animation for Taste / Impeccable / Apex skins
 * - "pixel"  (auto-enabled under data-skin="agentpager" or mode="pixel"):
 *            Authentic 8-bit retro 11fps stepped pixel-matrix animation with discrete
 *            pixel blocks, hand-crafted multi-scale pixel airplane sprites, blinking
 *            1x1 pixel trail, 8-bit '+' star twinkle, and crisp 1-by-1 pixel dot heartbeat!
 *
 * Usage:
 *   <voport-loader size="64"></voport-loader>
 *   <voport-loader size="64" mode="pixel"></voport-loader>
 *   <voport-loader size="20" compact></voport-loader>
 */
(function (global) {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const DURATION_SEC = 3.4;
  const PIXEL_FPS = 11; // Authentic retro 8-bit stepped cadence

  // Official VoPort vector bar geometry (viewBox 0..36)
  const BARS = [
    { x: 5.4,  cy: 20.0,  half: 3.1   },
    { x: 11.2, cy: 19.0,  half: 7.1   },
    { x: 17.0, cy: 18.75, half: 10.35 },
    { x: 22.8, cy: 19.5,  half: 6.6   },
    { x: 28.6, cy: 21.75, half: 3.35  }
  ];

  // Authentic 8-bit 24x24 pixel matrix bar columns (matching app-icon-pixel.png proportions)
  // Each column is 2 grid cells wide, resting as a 2x2 pixel dot at rows 15..16
  const PX_BARS = [
    { col: 2,  cy: 15.5, maxHalf: 3 }, // height up to 6 cells
    { col: 6,  cy: 14.5, maxHalf: 5 }, // height up to 10 cells
    { col: 10, cy: 14.0, maxHalf: 7 }, // tallest center column (up to 14 cells)
    { col: 14, cy: 15.0, maxHalf: 5 }, // height up to 10 cells
    { col: 18, cy: 16.5, maxHalf: 3 }  // height up to 6 cells
  ];
  const PX_DOT_ROW = 16; // baseline row for 2x2 pixel dots

  // Hand-crafted 8-bit pixel paper airplane sprites (relative to sprite anchor (0,0) = nose-center)
  // Cell types: 'm' = main fill, 'd' = dark fold crease, 'h' = bright nose highlight
  const PX_SPRITE_SMALL = [
    [ 1, -1, 'h'],
    [ 0,  0, 'm'], [ 1,  0, 'd'],
    [-1,  0, 'm'], [ 0,  1, 'm']
  ];
  const PX_SPRITE_MED = [
    [ 2, -2, 'h'],
    [ 0, -1, 'm'], [ 1, -1, 'm'], [ 2, -1, 'd'],
    [-2,  0, 'm'], [-1,  0, 'm'], [ 0,  0, 'd'], [ 1,  0, 'm'],
    [ 0,  1, 'd'], [ 1,  1, 'm'],
    [ 0,  2, 'm']
  ];
  // Full VoPort pixel airplane (faithful to app-icon-pixel.png!)
  const PX_SPRITE_FULL = [
    [ 2, -3, 'm'], [ 3, -3, 'h'],
    [ 0, -2, 'm'], [ 1, -2, 'm'], [ 2, -2, 'd'], [ 3, -2, 'm'],
    [-2, -1, 'm'], [-1, -1, 'm'], [ 0, -1, 'm'], [ 1, -1, 'd'], [ 2, -1, 'm'],
    [-4,  0, 'm'], [-3,  0, 'm'], [-2,  0, 'm'], [-1,  0, 'm'], [ 0,  0, 'd'], [ 1,  0, 'm'], [ 2,  0, 'm'],
    [-1,  1, 'd'], [ 0,  1, 'm'], [ 1,  1, 'm'],
    [-1,  2, 'd'], [ 0,  2, 'm'], [ 1,  2, 'm'],
    [ 0,  3, 'm'],
    [ 0,  4, 'm']
  ];

  const PX = 28.5;
  const PY = 9.2;
  const DOT_Y = 20.6;
  const PERCH_TY = -1.6;
  const PLANE_BASE_ANGLE_DEG = Math.atan2(3.2 - PY, 33.8 - PX) * 180 / Math.PI;
  const WAKE_STARTS = [0.17, 0.25, 0.33, 0.38, 0.42];
  const DOT_SEQ_ORDER = [3, 4, 0, 1, 2]; // #3 -> #4 -> #5 -> #1 -> #2

  // Math / Easing helpers
  const clamp = (v, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const smoothstep = (e0, e1, x) => {
    const t = clamp((x - e0) / (e1 - e0));
    return t * t * (3 - 2 * t);
  };
  const easeInOutSine = t => -(Math.cos(Math.PI * t) - 1) / 2;
  const easeInCubic = t => t * t * t;
  const easeOutCubic = t => 1 - Math.pow(1 - t, 3);
  const easeOutBack = t => {
    const c1 = 1.5, c3 = c1 + 1;
    return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2);
  };

  function evalSwoopArc(u) {
    const inv = 1 - u;
    const endY = PY + PERCH_TY; // 7.6
    const x = inv * inv * (-2.0) + 2 * inv * u * 11.5 + u * u * PX;
    const y = inv * inv * 6.2    + 2 * inv * u * 10.4 + u * u * endY;
    const vx = 2 * inv * (11.5 - (-2.0)) + 2 * u * (PX - 11.5);
    const vy = 2 * inv * (10.4 - 6.2)    + 2 * u * (endY - 10.4);
    return { x, y, vx, vy };
  }

  function qSpringGrow(u) {
    if (u <= 0) return { val: 0, vel: 0 };
    if (u >= 1) return { val: 0.90, vel: 0 };
    if (u < 0.36) {
      const t = easeOutCubic(u / 0.36);
      return { val: lerp(0, 1.12, t), vel: 3.6 * (1 - t) };
    } else if (u < 0.68) {
      const t = easeInOutSine((u - 0.36) / 0.32);
      return { val: lerp(1.12, 0.76, t), vel: -2.4 * Math.sin(t * Math.PI) };
    } else {
      const t = easeInOutSine((u - 0.68) / 0.32);
      return { val: lerp(0.76, 0.90, t), vel: 1.0 * Math.sin(t * Math.PI) };
    }
  }

  function dotHeartbeatWidth(u, baseW) {
    const scale = baseW / 3.8;
    if (u <= 0 || u >= 1) return baseW;
    if (u < 0.34) return lerp(3.8, 5.6, easeOutCubic(u / 0.34)) * scale;
    if (u < 0.70) return lerp(5.6, 2.55, easeInOutSine((u - 0.34) / 0.36)) * scale;
    return lerp(2.55, 3.8, easeOutBack((u - 0.70) / 0.30)) * scale;
  }

  function svgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        el.setAttribute(k, v);
      }
    }
    return el;
  }

  function detectPixelMode(host, explicitMode) {
    if (explicitMode === 'pixel') return true;
    if (explicitMode === 'vector') return false;
    if (host.closest && host.closest('[data-skin="agentpager"], .skin-agentpager')) return true;
    return document.documentElement.getAttribute('data-skin') === 'agentpager';
  }

  // Shared single rAF scheduler across all visible VoPortLoader instances
  const activeInstances = new Set();
  const allInstances = new Set();
  let rafId = null;
  let lastTs = 0;

  function tickAll(now) {
    if (activeInstances.size === 0 || document.hidden) {
      rafId = null;
      return;
    }
    const dt = lastTs ? Math.min(0.05, (now - lastTs) / 1000) : 0;
    lastTs = now;
    activeInstances.forEach(inst => inst._step(dt));
    rafId = requestAnimationFrame(tickAll);
  }

  function ensureScheduler() {
    if (!rafId && activeInstances.size > 0 && !document.hidden) {
      lastTs = performance.now();
      rafId = requestAnimationFrame(tickAll);
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && activeInstances.size > 0) {
      lastTs = performance.now();
      ensureScheduler();
    }
  });

  // Watch <html data-skin="..."> changes so switching to/from AgentPager updates all loaders live!
  if (typeof MutationObserver !== 'undefined' && document.documentElement) {
    const skinMo = new MutationObserver(() => {
      allInstances.forEach(inst => inst._checkModeChange());
    });
    skinMo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-skin'] });
  }

  // Shared IntersectionObserver to pause off-screen loaders automatically
  const io = typeof IntersectionObserver !== 'undefined'
    ? new IntersectionObserver(entries => {
        entries.forEach(entry => {
          const inst = entry.target._vpLoaderInst;
          if (inst) inst._setVisible(entry.isIntersecting);
        });
      }, { threshold: 0.01 })
    : null;

  class VoPortLoaderController {
    constructor(host, options = {}) {
      this.host = host;
      this.size = Number(options.size || 56);
      this.speed = Number(options.speed != null ? options.speed : 1.0);
      this.compact = Boolean(options.compact || this.size <= 28);
      this.explicitMode = options.mode || 'auto';
      this.isPixel = detectPixelMode(host, this.explicitMode);
      this.simTime = Number(options.phaseOffset || 0);
      this._lastPixelFrame = -1;
      this.isVisible = true;
      this.paused = false;

      this._reducedMotion = Boolean(
        global.matchMedia && global.matchMedia('(prefers-reduced-motion: reduce)').matches
      );

      this._buildDOM();
      this.host._vpLoaderInst = this;
      allInstances.add(this);
      if (io) io.observe(this.host);
      this._syncActive();
      this._render(this.simTime);
    }

    _checkModeChange() {
      const nextPixel = detectPixelMode(this.host, this.explicitMode);
      if (nextPixel !== this.isPixel) {
        this.isPixel = nextPixel;
        this._lastPixelFrame = -1;
        this._buildDOM();
        this._render(this.simTime);
      }
    }

    _buildDOM() {
      if (this.isPixel) {
        this._buildPixelDOM();
      } else {
        this._buildVectorDOM();
      }
    }

    /* ==================== VECTOR DOM ==================== */
    _buildVectorDOM() {
      const baseStroke = this.compact ? 4.2 : 3.8;
      this.baseStroke = baseStroke;

      const svg = svgEl('svg', {
        class: 'voport-loader-svg',
        width: String(this.size),
        height: String(this.size),
        viewBox: '-6 -8 48 48',
        fill: 'none',
        'aria-hidden': 'true'
      });
      svg.style.display = 'block';
      svg.style.overflow = 'visible';

      this.trail = svgEl('path', {
        d: '',
        stroke: 'var(--vp-loader-accent, var(--accent-codex, currentColor))',
        'stroke-width': this.compact ? '1.8' : '1.5',
        'stroke-linecap': 'round',
        'stroke-dasharray': '2.4 3.0',
        fill: 'none',
        opacity: '0'
      });

      this.trail2 = svgEl('path', {
        d: '',
        stroke: 'var(--vp-loader-accent, var(--accent-codex, currentColor))',
        'stroke-width': '1.05',
        'stroke-linecap': 'round',
        fill: 'none',
        opacity: '0'
      });

      this.glint = svgEl('path', {
        d: 'M0 -3.2 L0.8 -0.8 L3.2 0 L0.8 0.8 L0 3.2 L-0.8 0.8 L-3.2 0 L-0.8 -0.8 Z',
        fill: 'var(--vp-loader-accent, var(--accent-gemini, currentColor))',
        opacity: '0'
      });

      const barsGroup = svgEl('g', {
        'stroke-width': String(baseStroke),
        'stroke-linecap': 'round'
      });

      this.bars = BARS.map((b, i) => {
        const line = svgEl('line', {
          x1: String(b.x),
          y1: String(DOT_Y),
          x2: String(b.x),
          y2: String(DOT_Y),
          stroke: i === 2
            ? 'var(--vp-loader-bar-center, var(--accent-gemini, var(--vp-loader-bar, currentColor)))'
            : 'var(--vp-loader-bar, var(--accent-codex, currentColor))'
        });
        barsGroup.appendChild(line);
        return line;
      });

      this.plane = svgEl('g', { opacity: '0' });
      this.plane.appendChild(svgEl('path', {
        d: 'M33.8 3.2L22.2 8.6L27.5 10.8L29.6 16.0L33.8 3.2Z',
        fill: 'var(--vp-loader-plane, var(--accent-codex, currentColor))'
      }));
      this.plane.appendChild(svgEl('path', {
        d: 'M33.8 3.2L27.5 10.8L29.6 16.0L33.8 3.2Z',
        fill: 'var(--vp-loader-fold, rgba(0, 0, 0, 0.22))'
      }));

      svg.appendChild(this.trail);
      if (!this.compact) {
        svg.appendChild(this.trail2);
        svg.appendChild(this.glint);
      }
      svg.appendChild(barsGroup);
      svg.appendChild(this.plane);

      this.svg = svg;
      this.host.innerHTML = '';
      this.host.appendChild(svg);
    }

    /* ==================== 8-BIT PIXEL DOM (24x24 integer grid) ==================== */
    _buildPixelDOM() {
      const svg = svgEl('svg', {
        class: 'voport-loader-svg is-pixel',
        width: String(this.size),
        height: String(this.size),
        viewBox: '-2 -2 28 28',
        fill: 'none',
        'shape-rendering': 'crispEdges',
        'aria-hidden': 'true'
      });
      svg.style.display = 'block';
      svg.style.overflow = 'visible';
      svg.style.imageRendering = 'pixelated';

      this.pxTrailGroup = svgEl('g');
      this.pxBarsGroup = svgEl('g');
      this.pxPlaneGroup = svgEl('g');
      this.pxGlintGroup = svgEl('g');

      svg.appendChild(this.pxTrailGroup);
      svg.appendChild(this.pxBarsGroup);
      svg.appendChild(this.pxPlaneGroup);
      if (!this.compact) svg.appendChild(this.pxGlintGroup);

      this.svg = svg;
      this.host.innerHTML = '';
      this.host.appendChild(svg);
    }

    setSize(px) {
      this.size = Number(px);
      this.compact = this.size <= 28;
      this.svg.setAttribute('width', String(this.size));
      this.svg.setAttribute('height', String(this.size));
    }

    setMode(mode) {
      this.explicitMode = mode || 'auto';
      this._checkModeChange();
    }

    setSpeed(s) {
      this.speed = Number(s);
      this._syncActive();
    }

    pause() {
      this.paused = true;
      this._syncActive();
    }

    play() {
      this.paused = false;
      this._syncActive();
    }

    destroy() {
      activeInstances.delete(this);
      allInstances.delete(this);
      if (io) io.unobserve(this.host);
      delete this.host._vpLoaderInst;
    }

    _setVisible(visible) {
      this.isVisible = visible;
      this._syncActive();
    }

    _syncActive() {
      if (this.isVisible && !this.paused && this.speed > 0 && this.host.isConnected) {
        activeInstances.add(this);
        ensureScheduler();
      } else {
        activeInstances.delete(this);
      }
    }

    _step(dt) {
      if (!this.host.isConnected) {
        this.destroy();
        return;
      }
      this.simTime += dt * this.speed;
      this._render(this.simTime);
    }

    _render(timeSec) {
      if (this.isPixel) {
        this._renderPixel(timeSec);
      } else {
        this._renderVector(timeSec);
      }
    }

    /* ==================== 8-BIT RETRO PIXEL RENDERER (11 FPS STEPPED) ==================== */
    _renderPixel(timeSec) {
      // Quantize time to authentic 11 FPS retro cadence (noticeably crisp & stepped, not 60fps smooth!)
      const frameIdx = this._reducedMotion ? 0 : Math.floor(timeSec * PIXEL_FPS);
      if (frameIdx === this._lastPixelFrame) return;
      this._lastPixelFrame = frameIdx;

      const steppedSec = frameIdx / PIXEL_FPS;
      const p = this._reducedMotion ? 0.48 : ((steppedSec % DURATION_SEC) / DURATION_SEC);
      const cellGap = this.compact ? 0.08 : 0.14; // subtle dark retro LCD matrix grid line between blocks
      const cellSize = 1 - cellGap;

      const barFill = 'var(--vp-loader-bar, currentColor)';
      const centerFill = 'var(--vp-loader-bar-center, var(--vp-loader-bar, currentColor))';
      const planeFill = 'var(--vp-loader-plane, var(--vp-loader-bar, currentColor))';
      const foldFill = 'var(--vp-loader-pixel-fold, var(--vp-loader-fold, rgba(128, 128, 128, 0.42)))';
      const hiFill = 'var(--vp-loader-pixel-hi, var(--vp-loader-bar-center, currentColor))';
      const accentFill = 'var(--vp-loader-accent, var(--vp-loader-bar, currentColor))';

      // Helper to stamp a single crisp pixel cell
      const putCell = (group, x, y, fill, opacity = 1) => {
        const r = svgEl('rect', {
          x: (x + cellGap * 0.5).toFixed(2),
          y: (y + cellGap * 0.5).toFixed(2),
          width: cellSize.toFixed(2),
          height: cellSize.toFixed(2),
          fill
        });
        if (opacity < 0.99) r.setAttribute('opacity', opacity.toFixed(2));
        group.appendChild(r);
      };

      // Clear groups
      this.pxBarsGroup.innerHTML = '';
      this.pxPlaneGroup.innerHTML = '';
      this.pxTrailGroup.innerHTML = '';
      if (this.pxGlintGroup) this.pxGlintGroup.innerHTML = '';

      // --- 1. PIXEL BARS (Discrete stacked blocks + 1-by-1 pixel dot heartbeat #3->#4->#5->#1->#2) ---
      PX_BARS.forEach((b, i) => {
        const fill = i === 2 ? centerFill : barFill;
        let blocks = 0; // 0 => dot mode; >=1 => stacked block rows
        let dotState = 'normal'; // 'normal' (2x2), 'big' (2x2 + bright cross), 'small' (1x1)
        let colOp = 0.78;

        if (p < 0.53) {
          const u = clamp((p - WAKE_STARTS[i]) / 0.21);
          if (u > 0) {
            const sp = qSpringGrow(u);
            // Quantize to discrete integer half-blocks (with +1 block Q-elastic overshoot!)
            blocks = Math.max(1, Math.round(sp.val * b.maxHalf));
            colOp = u > 0.15 ? 1.0 : 0.85;
          }
        } else if (p < 0.76) {
          const tr = p - 0.53 - (4 - i) * 0.009;
          colOp = 1.0;
          if (tr <= 0) {
            blocks = Math.max(1, Math.round(0.90 * b.maxHalf));
          } else if (tr < 0.075) {
            const u = tr / 0.075;
            blocks = Math.max(1, Math.round(lerp(0.90, 0.25, u) * b.maxHalf));
          } else if (tr < 0.125) {
            const u = (tr - 0.075) / 0.050;
            blocks = Math.max(1, Math.round(lerp(0.25, 0.52, u) * b.maxHalf));
          } else if (tr < 0.175) {
            const u = (tr - 0.125) / 0.050;
            blocks = Math.round(lerp(0.52, 0, u) * b.maxHalf);
          } else {
            blocks = 0;
            colOp = 0.78;
          }
        } else {
          blocks = 0;
          const beatStart = 0.765 + DOT_SEQ_ORDER[i] * 0.028;
          const ru = clamp((p - beatStart) / 0.105);
          if (ru > 0 && ru < 1) {
            if (ru < 0.36) {
              dotState = 'big';
              colOp = 1.0;
            } else if (ru < 0.72) {
              dotState = 'small';
              colOp = 0.90;
            } else {
              dotState = 'normal';
              colOp = 1.0;
            }
          }
        }

        if (blocks === 0) {
          // Render 2x2 resting dot, 3x3-like expanded pixel pulse, or 1x1 tiny shrink!
          if (dotState === 'normal') {
            putCell(this.pxBarsGroup, b.col,     PX_DOT_ROW,     fill, colOp);
            putCell(this.pxBarsGroup, b.col + 1, PX_DOT_ROW,     fill, colOp);
            putCell(this.pxBarsGroup, b.col,     PX_DOT_ROW + 1, fill, colOp);
            putCell(this.pxBarsGroup, b.col + 1, PX_DOT_ROW + 1, fill, colOp);
          } else if (dotState === 'big') {
            // Bold expanded 8-bit pixel diamond/block (top + bottom + sides!)
            putCell(this.pxBarsGroup, b.col,     PX_DOT_ROW - 1, fill, 1.0);
            putCell(this.pxBarsGroup, b.col + 1, PX_DOT_ROW - 1, fill, 1.0);
            putCell(this.pxBarsGroup, b.col,     PX_DOT_ROW,     hiFill, 0.95);
            putCell(this.pxBarsGroup, b.col + 1, PX_DOT_ROW,     fill, 1.0);
            putCell(this.pxBarsGroup, b.col,     PX_DOT_ROW + 1, fill, 1.0);
            putCell(this.pxBarsGroup, b.col + 1, PX_DOT_ROW + 1, fill, 1.0);
            putCell(this.pxBarsGroup, b.col,     PX_DOT_ROW + 2, fill, 1.0);
            putCell(this.pxBarsGroup, b.col + 1, PX_DOT_ROW + 2, fill, 1.0);
          } else {
            // Crisp single-pixel shrink before snapping back to 2x2!
            putCell(this.pxBarsGroup, b.col,     PX_DOT_ROW + 1, fill, colOp);
          }
        } else {
          // Discrete vertical stack of 2-pixel-wide LED cells!
          const topRow = Math.round(b.cy - blocks);
          const botRow = Math.round(b.cy + blocks);
          for (let row = topRow; row <= botRow; row++) {
            // Topmost left pixel gets a crisp retro LED specular pop
            const isCap = row === topRow;
            putCell(this.pxBarsGroup, b.col,     row, isCap ? fill : fill, isCap ? colOp : colOp * 0.92);
            putCell(this.pxBarsGroup, b.col + 1, row, fill, colOp * 0.80);
          }
        }
      });

      // --- 2. PIXEL PAPER AIRPLANE (Integer grid steps + discrete Small/Med/Full sprites!) ---
      // Map vector coordinates (0..36) onto 24x24 pixel matrix
      const PERCH_GX = 19, PERCH_GY = 5;
      let gx = PERCH_GX, gy = PERCH_GY, sprite = null, planeOp = 1.0;

      if (p < 0.43) {
        const raw = p / 0.43;
        const u = lerp(raw, easeInOutSine(raw), 0.38);
        const inv = 1 - u;
        // Swoop-down -> pull-up arc mapped to integer pixel cells!
        gx = Math.round(inv * inv * (-1) + 2 * inv * u * 8 + u * u * PERCH_GX);
        gy = Math.round(inv * inv * 4    + 2 * inv * u * 7 + u * u * PERCH_GY);

        sprite = u < 0.36 ? PX_SPRITE_SMALL : (u < 0.72 ? PX_SPRITE_MED : PX_SPRITE_FULL);
        planeOp = p < 0.08 ? 0.55 : 1.0;

        // Blinking 1x1 retro pixel slipstream dots behind the plane
        if (u > 0.12 && (frameIdx % 2 === 0)) {
          putCell(this.pxTrailGroup, gx - 4, gy + 1, accentFill, 0.75);
          putCell(this.pxTrailGroup, gx - 6, gy + 2, accentFill, 0.40);
        } else if (u > 0.16) {
          putCell(this.pxTrailGroup, gx - 3, gy + 1, accentFill, 0.65);
          putCell(this.pxTrailGroup, gx - 5, gy + 1, accentFill, 0.35);
        }
      } else if (p < 0.52) {
        // Weightless 1-pixel hover step at top-right perch
        gx = PERCH_GX + (p > 0.47 ? 1 : 0);
        gy = PERCH_GY - (p > 0.47 ? 1 : 0);
        sprite = PX_SPRITE_FULL;
      } else if (p < 0.71) {
        // Crisp stepped diagonal 8-bit launch UP-RIGHT!
        const u = easeInCubic((p - 0.52) / 0.19);
        gx = Math.round(lerp(PERCH_GX + 1, 31, u));
        gy = Math.round(lerp(PERCH_GY - 1, -8, u));
        sprite = u < 0.55 ? PX_SPRITE_FULL : PX_SPRITE_MED;
        planeOp = u > 0.60 ? 0.55 : 1.0;

        // Stepped blinking 8-bit launch trail pixels
        for (let k = 1; k <= 3; k++) {
          const tx = gx - k * 2 - (frameIdx % 2);
          const ty = gy + k * 2 + (frameIdx % 2);
          if (tx >= 0 && tx <= 24 && ty >= -2 && ty <= 24) {
            putCell(this.pxTrailGroup, tx, ty, accentFill, 0.85 - k * 0.22);
          }
        }

        // Classic 8-bit '+' pixel star twinkle at takeoff!
        if (this.pxGlintGroup && p >= 0.52 && p < 0.65) {
          const sx = 22, sy = 2;
          const bigStar = (frameIdx % 2 === 0);
          putCell(this.pxGlintGroup, sx, sy, hiFill, 1.0);
          if (bigStar) {
            putCell(this.pxGlintGroup, sx - 1, sy, accentFill, 0.9);
            putCell(this.pxGlintGroup, sx + 1, sy, accentFill, 0.9);
            putCell(this.pxGlintGroup, sx, sy - 1, accentFill, 0.9);
            putCell(this.pxGlintGroup, sx, sy + 1, accentFill, 0.9);
          }
        }
      }

      if (sprite) {
        sprite.forEach(([dx, dy, kind]) => {
          const cx = gx + dx;
          const cy = gy + dy;
          if (cx >= -2 && cx <= 25 && cy >= -3 && cy <= 25) {
            const cFill = kind === 'h' ? hiFill : (kind === 'd' ? foldFill : planeFill);
            putCell(this.pxPlaneGroup, cx, cy, cFill, planeOp);
          }
        });
      }
    }

    /* ==================== SMOOTH 60FPS VECTOR RENDERER ==================== */
    _renderVector(timeSec) {
      if (this._reducedMotion) {
        const op = 0.65 + 0.35 * (0.5 + 0.5 * Math.sin(timeSec * 2.2));
        BARS.forEach((b, i) => {
          this.bars[i].setAttribute('y1', (b.cy - b.half).toFixed(2));
          this.bars[i].setAttribute('y2', (b.cy + b.half).toFixed(2));
          this.bars[i].setAttribute('opacity', op.toFixed(3));
        });
        this.plane.setAttribute('transform', '');
        this.plane.setAttribute('opacity', op.toFixed(3));
        return;
      }

      const p = (timeSec % DURATION_SEC) / DURATION_SEC;
      const baseW = this.baseStroke;
      const wScale = baseW / 3.8;

      let tx = 0, ty = PERCH_TY, rot = 0, sc = 1, op = 0;
      let trailD = '', trailOp = 0, trail2D = '', trail2Op = 0;
      let glintX = 33.8, glintY = 1.6, glintSc = 0, glintRot = 0, glintOp = 0;

      if (p < 0.43) {
        const raw = p / 0.43;
        const u = lerp(raw, easeInOutSine(raw), 0.38);
        const pt = evalSwoopArc(u);
        tx = pt.x - PX;
        ty = pt.y - PY;
        const tangentDeg = Math.atan2(pt.vy, pt.vx) * 180 / Math.PI;
        rot = lerp((tangentDeg - PLANE_BASE_ANGLE_DEG) * 0.55, 0, smoothstep(0.66, 1.0, u));
        sc = lerp(0.32, 1.0, easeInOutSine(u));
        op = easeOutCubic(clamp(p / 0.12));

        const uEnd = Math.max(0, u - 0.045);
        const uStart = Math.max(0, u - 0.26);
        const a = evalSwoopArc(uStart), b = evalSwoopArc((uStart + uEnd) * 0.5), c = evalSwoopArc(uEnd);
        trailD = `M ${(a.x - 2.6).toFixed(1)} ${(a.y + 1.5).toFixed(1)} Q ${(b.x - 2.6).toFixed(1)} ${(b.y + 1.5).toFixed(1)} ${(c.x - 2.6).toFixed(1)} ${(c.y + 1.5).toFixed(1)}`;
        trailOp = Math.sin(raw * Math.PI) * 0.44;
      } else if (p < 0.52) {
        const u = easeInOutSine((p - 0.43) / 0.09);
        tx = lerp(0, 1.0, u);
        ty = lerp(PERCH_TY, PERCH_TY - 0.9, u);
        rot = lerp(0, -3.5, u);
        sc = lerp(1.0, 1.03, Math.sin(u * Math.PI));
        op = 1.0;
      } else if (p < 0.71) {
        const u = easeInCubic((p - 0.52) / 0.19);
        tx = lerp(1.0, 24.0, u);
        ty = lerp(PERCH_TY - 0.9, -21.5, u);
        rot = lerp(-3.5, -12, Math.min(1, u * 1.4));
        sc = lerp(1.0, 0.72, u);
        op = u > 0.52 ? 1 - (u - 0.52) / 0.48 : 1;

        trailD = `M ${(26.4 + tx * 0.20).toFixed(1)} ${(9.2 + ty * 0.20).toFixed(1)} L ${(28.6 + tx * 0.86).toFixed(1)} ${(7.8 + ty * 0.86).toFixed(1)}`;
        trailOp = Math.sin(clamp((p - 0.52) / 0.17) * Math.PI) * 0.88;

        if (!this.compact) {
          trail2D = `M ${(24.4 + tx * 0.30).toFixed(1)} ${(11.4 + ty * 0.30).toFixed(1)} L ${(26.8 + tx * 0.72).toFixed(1)} ${(9.9 + ty * 0.72).toFixed(1)}`;
          trail2Op = Math.sin(clamp((p - 0.53) / 0.14) * Math.PI) * 0.48;

          const gu = clamp((p - 0.51) / 0.13);
          if (gu > 0 && gu < 1) {
            glintX = 33.4 + gu * 4.5;
            glintY = 2.0 - gu * 4.0;
            glintSc = Math.sin(gu * Math.PI) * 0.95;
            glintRot = gu * 45;
            glintOp = Math.sin(gu * Math.PI) * 0.92;
          }
        }
      } else {
        op = 0;
      }

      BARS.forEach((b, i) => {
        let scale = 0.01, yOff = DOT_Y - b.cy, sw = baseW, barOp = 0.78;
        const barMult = i === 4 ? 0.88 : (i === 3 ? 0.93 : (i === 2 ? 0.93 : 0.98));
        const restScale = 0.90 * barMult;

        if (p < 0.53) {
          const u = clamp((p - WAKE_STARTS[i]) / 0.21);
          if (u > 0) {
            const sp = qSpringGrow(u);
            scale = Math.max(0.01, sp.val * barMult);
            yOff = lerp(DOT_Y - b.cy, 0, clamp(sp.val / 0.90, 0, 1.02));
            sw = clamp(3.8 - sp.vel * 0.09, 3.42, 4.18) * wScale;
            barOp = lerp(0.78, 1.0, easeOutCubic(clamp(u * 2.2)));
          }
        } else if (p < 0.76) {
          const tr = p - 0.53 - (4 - i) * 0.009;
          barOp = 1.0;
          if (tr <= 0) {
            scale = restScale;
            yOff = 0;
          } else if (tr < 0.075) {
            const u = easeInOutSine(tr / 0.075);
            scale = lerp(restScale, 0.24, u);
            yOff = lerp(0, (DOT_Y - b.cy) * 0.72, u);
            sw = (3.8 + Math.sin(u * Math.PI) * 0.34) * wScale;
          } else if (tr < 0.125) {
            const u = easeInOutSine((tr - 0.075) / 0.050);
            scale = lerp(0.24, 0.46, u);
            yOff = lerp((DOT_Y - b.cy) * 0.72, (DOT_Y - b.cy) * 0.44 - 0.5 * Math.sin(u * Math.PI), u);
            sw = (3.8 - Math.sin(u * Math.PI) * 0.22) * wScale;
          } else if (tr < 0.175) {
            const u = easeInOutSine((tr - 0.125) / 0.050);
            scale = lerp(0.46, 0.01, u);
            yOff = lerp((DOT_Y - b.cy) * 0.44, DOT_Y - b.cy, u);
            sw = (3.8 + Math.sin(u * Math.PI) * 0.24) * wScale;
            barOp = lerp(1.0, 0.78, u);
          } else {
            scale = 0.01;
            yOff = DOT_Y - b.cy;
            barOp = 0.78;
          }
        } else {
          scale = 0.01;
          yOff = DOT_Y - b.cy;
          const beatStart = 0.765 + DOT_SEQ_ORDER[i] * 0.028;
          const ru = clamp((p - beatStart) / 0.105);
          if (ru > 0 && ru < 1) {
            sw = dotHeartbeatWidth(ru, baseW);
            barOp = 0.78 + Math.sin(ru * Math.PI) * 0.22;
          }
        }

        const h = Math.max(0.01, b.half * scale);
        const cy = b.cy + yOff;
        const line = this.bars[i];
        line.setAttribute('y1', (cy - h).toFixed(2));
        line.setAttribute('y2', (cy + h).toFixed(2));
        line.setAttribute('stroke-width', sw.toFixed(2));
        line.setAttribute('opacity', barOp.toFixed(3));
      });

      this.plane.setAttribute(
        'transform',
        `translate(${tx.toFixed(2)} ${ty.toFixed(2)}) translate(${PX} ${PY}) rotate(${rot.toFixed(2)}) scale(${sc.toFixed(3)} ${sc.toFixed(3)}) translate(${-PX} ${-PY})`
      );
      this.plane.setAttribute('opacity', clamp(op, 0, 1).toFixed(3));
      this.trail.setAttribute('d', trailD);
      this.trail.setAttribute('opacity', trailOp.toFixed(3));

      if (!this.compact) {
        this.trail2.setAttribute('d', trail2D);
        this.trail2.setAttribute('opacity', trail2Op.toFixed(3));
        this.glint.setAttribute(
          'transform',
          `translate(${glintX.toFixed(1)} ${glintY.toFixed(1)}) rotate(${glintRot.toFixed(1)}) scale(${glintSc.toFixed(3)})`
        );
        this.glint.setAttribute('opacity', glintOp.toFixed(3));
      }
    }
  }

  // Register <voport-loader> Web Component
  if (typeof customElements !== 'undefined' && !customElements.get('voport-loader')) {
    class VoPortLoaderElement extends HTMLElement {
      static get observedAttributes() {
        return ['size', 'speed', 'mode'];
      }
      connectedCallback() {
        if (!this.style.display) this.style.display = 'inline-flex';
        this.style.alignItems = 'center';
        this.style.justifyContent = 'center';
        if (!this._ctrl) {
          this._ctrl = new VoPortLoaderController(this, {
            size: this.getAttribute('size') || 56,
            speed: this.getAttribute('speed') != null ? this.getAttribute('speed') : 1.0,
            compact: this.hasAttribute('compact'),
            mode: this.getAttribute('mode') || 'auto'
          });
        } else {
          this._ctrl._checkModeChange();
          this._ctrl._syncActive();
        }
      }
      disconnectedCallback() {
        if (this._ctrl) this._ctrl.pause();
      }
      attributeChangedCallback(name, oldVal, newVal) {
        if (!this._ctrl || oldVal === newVal) return;
        if (name === 'size') this._ctrl.setSize(newVal);
        if (name === 'speed') this._ctrl.setSpeed(newVal);
        if (name === 'mode') this._ctrl.setMode(newVal);
      }
    }
    customElements.define('voport-loader', VoPortLoaderElement);
  }

  // Public JS API
  global.VoPortLoader = {
    DURATION_SEC,
    PIXEL_FPS,
    mount(container, options) {
      return new VoPortLoaderController(container, options);
    },
    create(options = {}) {
      const el = document.createElement('voport-loader');
      if (options.size) el.setAttribute('size', String(options.size));
      if (options.speed != null) el.setAttribute('speed', String(options.speed));
      if (options.compact) el.setAttribute('compact', '');
      if (options.mode) el.setAttribute('mode', options.mode);
      return el;
    }
  };
})(window);
