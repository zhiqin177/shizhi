import { useId } from "react";

// Layered silhouettes and fine contour lines keep the cover sharp at every
// reader width. All geometry is deterministic, including the small trees.
const peaks = [
  "M-4 153 Q36 135 47 139 T99 130 Q124 104 145 115 T186 121 L211 108 227 109 252 94 270 99 301 85 332 98 Q342 99 359 91 L382 80 408 85 V265 H-4Z",
  "M-4 147 Q39 128 64 135 L102 151 Q149 164 177 144 T229 130 L261 115 270 116 295 104 314 106 Q333 103 367 90 L407 83 V265 H-4Z",
  "M-4 116 Q24 119 46 131 L61 138 Q83 142 110 157 T182 169 Q225 168 251 149 T288 138 L316 123 Q333 121 350 111 L363 112 406 91 V265 H-4Z",
  "M-4 135 Q24 137 70 157 T158 185 L210 186 242 179 Q268 176 305 153 L346 137 380 132 404 122 V265 H-4Z",
  "M-4 156 L23 160 Q46 161 83 174 L119 187 Q147 190 199 202 Q260 213 292 192 L338 170 Q369 163 406 150 V265 H-4Z",
  "M-4 185 Q63 182 111 201 T210 211 Q243 207 273 210 T342 200 L406 171 V265 H-4Z",
];
const woods = [
  [4, 185, 39],
  [12, 186, 25],
  [25, 186, 44],
  [34, 187, 21],
  [41, 187, 33],
  [60, 189, 21],
  [68, 191, 31],
  [81, 195, 25],
  [89, 196, 15],
  [115, 205, 16],
  [125, 206, 12],
  [141, 209, 13],
  [318, 180, 16],
  [324, 177, 13],
  [334, 173, 23],
  [345, 171, 32],
  [354, 169, 24],
  [370, 166, 36],
  [381, 162, 46],
  [391, 160, 28],
  [399, 158, 44],
];
const pine =
  "M0 0 -2 7 -1 7 -4 12 -2 12 -5 16 -3 16 -7 22 -3 21 -8 27 -4 26 -9 32 -1 30 -1 36 1 36 1 30 8 32 4 26 8 27 3 21 6 22 3 16 5 16 2 12 4 12 1 7 2 7Z";

export function Landscape({ noon }: { noon: boolean }) {
  const name = useId();
  const sky = name + "sky",
    grain = name + "dots";
  const ink = noon
    ? ["#d6d8af", "#afc7ae", "#81aa96", "#568f7c", "#296e61", "#134e47"]
    : ["#7da499", "#588985", "#457574", "#2c6666", "#1c5056", "#0d343e"];
  return (
    <svg
      className="landscape"
      viewBox="0 0 400 255"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id={sky} x1="0%" y1="0%" x2="26%" y2="75%">
          <stop stopColor={noon ? "#e9efe0" : "#103745"} />
          <stop offset="1" stopColor={noon ? "#ffe8b9" : "#62948d"} />
        </linearGradient>
        <pattern
          id={grain}
          width="3.6"
          height="3.6"
          patternUnits="userSpaceOnUse"
        >
          <circle cx="1" cy="1" r=".52" fill={noon ? "#784a21" : "#e8f3d9"} />
        </pattern>
      </defs>
      <path d="M0 0H400V255H0Z" fill={"url(#" + sky + ")"} />
      <g transform="translate(307,74)">
        {[44, 56, 70, 86, 104].map((r, i) => (
          <circle
            key={r}
            r={r}
            stroke={noon ? "#cc7934" : "#e6eaca"}
            strokeWidth=".7"
            opacity={0.38 - i * 0.06}
            fill="none"
          />
        ))}
        {noon ? (
          <circle r="31" fill="#ed8943" />
        ) : (
          <path
            d="M6 -29A30 30 0 1 0 28 10A29 29 0 0 1 6 -29Z"
            fill="#ffedb5"
          />
        )}
      </g>
      {noon ? (
        <g
          stroke="#365e52"
          strokeWidth="1.35"
          strokeLinecap="round"
          fill="none"
        >
          <path d="M194 68q6-2 10 3 3-6 10-7M222 51q4-1 8 3 1-4 6-5M222 80q4-1 7 2 2-4 5-4" />
        </g>
      ) : (
        <g fill="#f5ecc8">
          {[
            [201, 29],
            [270, 38],
            [354, 45],
            [166, 90],
            [250, 95],
            [376, 65],
            [227, 63],
            [332, 15],
            [117, 13],
          ].map(([x, y], i) => (
            <path
              key={x}
              transform={
                "translate(" +
                x +
                "," +
                y +
                ") scale(" +
                (i % 3 ? 0.52 : 1) +
                ")"
              }
              d="M0-5Q0-.5 3.5 0Q0 .5 0 5Q0 .5-3.5 0Q0-.5 0-5Z"
            />
          ))}
        </g>
      )}
      <g
        opacity={noon ? 0.8 : 0.33}
        stroke={noon ? "#fffdf0" : "#bbdace"}
        fill="none"
        strokeLinecap="round"
      >
        <path
          d="M-5 106h93m-80-4h104m-46-4h36m142-16h91m-72 4h73m-77 4h36m32-28h80m-51-4h30"
          strokeWidth="1.2"
        />
      </g>
      {peaks.map((d, i) => (
        <g key={i}>
          <path d={d} fill={ink[i]} />
          {i > 0 &&
            Array.from({ length: 6 }, (_, n) => (
              <path
                d={d}
                key={n}
                transform={"translate(0 " + (3 + n * 3) + ")"}
                fill="none"
                stroke={noon ? "#fff2c7" : "#b4d4bd"}
                strokeWidth=".7"
                opacity={0.23 - n * 0.025}
              />
            ))}
          {(i === 4 || i === 5) &&
            woods
              .filter(([x]) => (i === 5 ? x < 180 : x > 180))
              .map(([x, y, h]) => (
                <path
                  key={x}
                  d={pine}
                  fill={ink[i]}
                  transform={
                    "translate(" + x + " " + (y - h) + ") scale(" + h / 35 + ")"
                  }
                />
              ))}
        </g>
      ))}
      <path d="M0 0H400V255H0Z" fill={"url(#" + grain + ")"} opacity=".18" />
    </svg>
  );
}
