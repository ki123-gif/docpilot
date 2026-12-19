import type { PointerEvent } from "react";

export function driftPlane(event: PointerEvent<HTMLElement>) {
  if (event.pointerType !== "mouse" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const el = event.currentTarget;
  const rect = el.getBoundingClientRect();
  el.style.setProperty("--flight-x", ((event.clientX - rect.left) / rect.width - 0.5) * 32 + "px");
  el.style.setProperty("--flight-y", ((event.clientY - rect.top) / rect.height - 0.5) * 22 + "px");
}
export function resetPlane(event: PointerEvent<HTMLElement>) {
  event.currentTarget.style.removeProperty("--flight-x");
  event.currentTarget.style.removeProperty("--flight-y");
}

// Layered contour illustration. Identical geometry on the server and the client.
function ridge(points: number[], rough: number, forest = 0) {
  const segments = 560;
  const path = ["M-2 1100"];
  for (let i = 0; i <= segments; i++) {
    const x = (800 * i) / segments;
    const t = ((points.length - 1) * i) / segments,
      j = Math.min(points.length - 2, Math.floor(t));
    const wave =
      Math.sin(x * 0.028) +
      0.45 * Math.sin(x * 0.082) +
      0.25 * Math.cos(x * 0.159) +
      0.14 * Math.sin(x * 0.341) +
      0.09 * Math.sin(x * 1.1);
    const y = Math.round(points[j] + (points[j + 1] - points[j]) * (t - j) + wave * rough);
    const tree =
      forest && i % 3 === 0
        ? Math.round(forest * (0.5 + 0.33 * Math.sin(x * 2.51) + 0.25 * Math.cos(x * 1.7)))
        : 0;
    path.push("L" + x.toFixed(1) + " " + (y - tree));
  }
  return path.join("") + "L802 1100Z";
}
const layers = [
  {
    p: [430, 432, 465, 433, 453, 431, 399, 414, 449, 428, 408, 432, 443, 397, 420, 433, 412],
    r: 9,
    a: "#d1c9a1",
    b: "#fff0c9",
  },
  {
    p: [390, 408, 462, 472, 493, 468, 450, 501, 509, 473, 468, 439, 458, 429, 394, 375],
    r: 10,
    a: "#92aaa0",
    b: "#f7e7bf",
  },
  {
    p: [416, 467, 516, 532, 511, 488, 534, 553, 559, 528, 492, 477, 453],
    r: 9,
    a: "#699592",
    b: "#e9dec1",
  },
  {
    p: [444, 475, 490, 527, 560, 581, 612, 598, 576, 550, 544, 541, 525, 490, 478, 451, 426],
    r: 9,
    a: "#437e7e",
    b: "#bed1b9",
    f: 4,
  },
  {
    p: [642, 659, 633, 610, 595, 587, 595, 630, 647, 653, 642, 610, 586, 574, 538, 506],
    r: 9,
    a: "#387974",
    b: "#91b4a5",
    f: 7,
  },
  {
    p: [491, 514, 547, 587, 623, 624, 641, 679, 704, 721, 739, 743, 785],
    r: 10,
    a: "#206566",
    b: "#59928a",
    f: 10,
  },
  {
    p: [827, 801, 779, 753, 755, 726, 701, 684, 675, 652, 618, 561],
    r: 12,
    a: "#175658",
    b: "#528b81",
    f: 14,
  },
  {
    p: [648, 678, 728, 759, 793, 822, 855, 866, 879, 850, 814, 779, 741],
    r: 13,
    a: "#124949",
    b: "#1e6762",
    f: 18,
  },
  {
    p: [970, 918, 929, 938, 910, 883, 867, 833, 796, 759, 726, 672],
    r: 11,
    a: "#0c3c3d",
    b: "#0b3838",
    f: 25,
  },
];
const paths = layers.map((l) => ridge(l.p, l.r, l.f));
export function Landscape() {
  return (
    <svg
      className="landscape"
      viewBox="0 0 800 1050"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          <stop stopColor="#78b6b0" />
          <stop offset=".22" stopColor="#c7dfcd" />
          <stop offset=".43" stopColor="#ffe7b9" />
          <stop offset=".58" stopColor="#ffe3b7" />
        </linearGradient>
        <radialGradient id="glow">
          <stop stopColor="#fff0b9" stopOpacity=".96" />
          <stop offset="1" stopColor="#fff2d0" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="sun" x2="0" y2="1">
          <stop stopColor="#fffdf1" />
          <stop offset="1" stopColor="#fff2bd" />
        </linearGradient>
        <linearGradient id="paper" x2=".8" y2="1">
          <stop stopColor="#fff" />
          <stop offset="1" stopColor="#ffefd3" />
        </linearGradient>
        <linearGradient id="mist" x2="0" y2="1">
          <stop stopColor="#e1f1de" stopOpacity="0" />
          <stop offset="1" stopColor="#fff3d6" stopOpacity=".62" />
        </linearGradient>
        <linearGradient id="shade" x2="0" y2="1">
          <stop stopColor="#002e2c" stopOpacity="0" />
          <stop offset="1" stopColor="#002926" stopOpacity=".84" />
        </linearGradient>
        <filter id="grain" x="0" y="0" width="100%" height="100%">
          <feTurbulence type="fractalNoise" baseFrequency=".61" numOctaves="3" stitchTiles="stitch" />
        </filter>
        <filter id="feather">
          <feGaussianBlur stdDeviation="11" />
        </filter>
        {layers.map((l, i) => (
          <linearGradient
            key={i}
            id={"ridge" + i}
            x2="0"
            gradientUnits="userSpaceOnUse"
            y1={Math.min(...l.p)}
            y2={Math.max(...l.p) + 80}
          >
            <stop stopColor={l.a} />
            <stop offset="1" stopColor={l.b} />
          </linearGradient>
        ))}
        <path
          id="pine"
          d="M0 0l-4 18 2-1-5 12 3-1-6 14 4-2-7 16 5-3-8 16 6-2-8 12 16-3v11h4V76l16 3-8-13 6 3-9-17 5 4-6-16 4 2-6-14 4 2-6-13 2 1Z"
        />
      </defs>
      <path fill="url(#sky)" d="M0 0h800v1050H0z" />
      <ellipse cx="546" cy="351" rx="355" ry="321" fill="url(#glow)" />
      <circle cx="552" cy="327" r="88" fill="url(#sun)" />
      <g fill="#fff8da" opacity=".48" filter="url(#feather)">
        <path d="M-40 180Q140 204 211 246L-40 225ZM840 270Q684 282 606 317L840 293ZM835 342Q602 355 476 364L835 370ZM-40 335Q105 304 307 371L-40 359Z" />
      </g>
      {paths.map((d, i) => (
        <g key={i}>
          <path d={d} fill={"url(#ridge" + i + ")"} />
          {i === 3 && (
            <path
              d="M-10 513Q151 569 410 569T810 430V700H-10Z"
              fill="url(#mist)"
              filter="url(#feather)"
            />
          )}
          {i === 5 && (
            <path
              d="M20 670Q240 726 430 664T880 534L860 830Q250 763 20 670Z"
              fill="url(#mist)"
              filter="url(#feather)"
            />
          )}
        </g>
      ))}
      <g fill="#0a3c3b">
        {Array.from({ length: 58 }, (_, i) => {
          const x = 810 - i * 6,
            h = 0.44 + 0.27 * Math.cos(i * 1.3) + 0.31 * Math.sin(i * 2.24) + 0.55 * (1 - i / 58);
          return (
            <use
              key={i}
              href="#pine"
              transform={`translate(${x} ${734 + i * 3.5 - h * 71}) scale(${h.toFixed(2)})`}
            />
          );
        })}
      </g>
      <path fill="url(#shade)" d="M0 657H800V1050H0z" />
      <g opacity=".78" fill="none" stroke="#385e59" strokeWidth="2.4" strokeLinecap="round">
        <path d="M163 349q8 -3 14 4q2-8 12-9M117 336q10-2 16 6q5-12 18-13M189 313q6-2 10 3q2-6 9-6M236 322q5 0 8 4q2-6 8-6" />
      </g>
      <g className="flight">
        <path
          d="M-30 230C81 307 227 288 249 246C276 190 174 190 193 249C217 324 346 320 419 254"
          fill="none"
          stroke="#fffefa"
          strokeWidth="2.4"
          strokeDasharray="8 9"
          strokeLinecap="round"
        />
        <g className="paper-plane" transform="translate(349 178) rotate(-11 106 56)">
          <path d="M0 35L245 1 76 82Z" fill="#fffdf5" />
          <path d="M76 82L245 1 95 130Z" fill="#72a59f" />
          <path d="M95 130L110 80 245 1Z" fill="#40766c" />
          <path d="M245 1L97 83 166 141Z" fill="url(#paper)" />
          <path d="M245 1L97 83 166 141Z" fill="none" stroke="#fff" strokeWidth="1.4" />
        </g>
      </g>
      <path
        d="M0 0H800V1050H0z"
        filter="url(#grain)"
        opacity=".185"
        style={{ mixBlendMode: "soft-light" }}
      />
    </svg>
  );
}
