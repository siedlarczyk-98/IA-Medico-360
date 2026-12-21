import { useId, type CSSProperties } from "react";

/**
 * Logo Médico 360 com animação de entrada (~2s, toca uma vez).
 *
 * Vive em `shared/` porque é a marca de todos os apps: a tela vazia do chat
 * (desktop e celular), a lista das calculadoras e o hero das landing pages.
 * Um arquivo só, para um ajuste na animação chegar a todos juntos.
 *
 * `variante`: "claro" (padrão) para fundo claro — "Médico" em tinta escura;
 * "escuro" para fundo escuro (o hero petróleo das landing pages), com "Médico"
 * claro. O "360" e o pingo do i ficam verdes nas duas: são a cor da marca.
 *
 * A tela que monta a logo de novo a cada visita (nova consulta, por exemplo)
 * faz a animação tocar de novo sem precisar trocar a `key`.
 * - Vetorial: nítida em qualquer tela; largura controlada por `width` ou CSS.
 * - Respeita prefers-reduced-motion (mostra a logo estática).
 * - Para tocar de novo, troque a `key` do componente (ex.: a cada nova consulta).
 */
type Props = {
  width?: number | string;
  className?: string;
  variante?: "claro" | "escuro";
  /**
   * Para telas de espera: depois de montado, o "360" dá uma volta completa de
   * tempos em tempos, um dígito depois do outro. Sem isto a logo pronta fica
   * parada, e uma espera longa parece tela travada.
   */
  girando?: boolean;
  /**
   * Quantos ms da animação já se passaram. A logo começa a se montar no HTML
   * estático, antes do JavaScript (ver `tempoDesdeAChegada`); quando o React
   * assume a tela, ela continua dali em vez de recomeçar.
   */
  desde?: number;
  /** Prefixo fixo dos ids internos, para a versão estática do `index.html`. */
  idBase?: string;
};

declare global {
  interface Window {
    /** Gravado pelo script inline do `index.html`, junto da logo estática. */
    __m360Inicio?: number;
  }
}

/**
 * Há quanto tempo a logo estática do `index.html` começou a se montar. Zero
 * quando não houve logo estática (teste, ou página sem ela).
 */
export function tempoDesdeAChegada(): number {
  if (typeof window === "undefined" || typeof window.__m360Inicio !== "number") return 0;
  return Math.max(0, performance.now() - window.__m360Inicio);
}

/** Cor de "Médico" e do arco, por fundo. O verde da marca não muda. */
const TINTA = { claro: "#0E252D", escuro: "#FDFFF4" } as const;

// Cada peça guarda o próprio atraso em `--a`; o atraso efetivo soma
// `--m360-dec`, negativo quando a animação deve continuar de onde parou (ver
// `desde`). Sem `desde`, `--m360-dec` é 0 e tudo é como antes.
const CSS = `.m360 *{transform-box:fill-box}
.m360 .rv{mask-type:luminance}
.m360 .sw{fill:none;stroke:#fff;stroke-width:44;stroke-dasharray:1 1;stroke-dashoffset:1;animation:m360-draw .55s cubic-bezier(.6,0,.2,1) forwards}
.m360 .sw2{--a:.18s}
.m360 .bar{transform-origin:50% 100%;transform:scaleY(0);animation:m360-grow .42s cubic-bezier(.3,1.4,.5,1) forwards}
.m360 .b1{--a:.38s}.m360 .b2{--a:.52s}
.m360 .l{opacity:0;transform:translateY(38px);animation:m360-up .5s cubic-bezier(.2,.9,.3,1.15) forwards}
.m360 .l1{--a:.66s}.m360 .l2{--a:.74s}.m360 .l3{--a:.82s}.m360 .l4{--a:.90s}.m360 .l5{--a:.98s}
.m360 .acc{--a:1.05s;opacity:0;transform-origin:0% 100%;transform:translate(-30px,-40px) rotate(-25deg);animation:m360-acc .45s cubic-bezier(.3,1.5,.5,1) forwards}
.m360 .dot{--a:1.1s;opacity:0;transform:translateY(-120px);animation:m360-drop .7s forwards}
.m360 .n{opacity:0;transform-origin:50% 50%;transform:rotate(-120deg) scale(.4);animation:m360-spin .6s cubic-bezier(.25,1.3,.45,1) forwards}
.m360 .n1{--a:1.28s}.m360 .n2{--a:1.38s}.m360 .n3{--a:1.48s}
.m360 .sw,.m360 .bar,.m360 .l,.m360 .acc,.m360 .dot,.m360 .n{animation-delay:calc(var(--a,0s) + var(--m360-dec,0s))}
.m360.girando .n{animation:m360-spin .6s cubic-bezier(.25,1.3,.45,1) forwards,m360-volta 3.2s infinite;animation-delay:calc(var(--a) + var(--m360-dec,0s)),calc(var(--a) + 1.4s + var(--m360-dec,0s))}
@keyframes m360-draw{to{stroke-dashoffset:0}}
@keyframes m360-grow{to{transform:scaleY(1)}}
@keyframes m360-up{to{opacity:1;transform:none}}
@keyframes m360-acc{to{opacity:1;transform:none}}
@keyframes m360-spin{to{opacity:1;transform:none}}
@keyframes m360-volta{0%{transform:rotate(0);animation-timing-function:cubic-bezier(.45,0,.2,1)}30%,100%{transform:rotate(360deg)}}
@keyframes m360-drop{
 0%{opacity:0;transform:translateY(-120px);animation-timing-function:cubic-bezier(.5,0,1,.5)}
 15%{opacity:1}
 55%{transform:translateY(0);animation-timing-function:cubic-bezier(0,.5,.5,1)}
 72%{transform:translateY(-28px);animation-timing-function:cubic-bezier(.5,0,1,.5)}
 88%{transform:translateY(0);animation-timing-function:cubic-bezier(0,.5,.5,1)}
 94%{transform:translateY(-6px)}
 100%{opacity:1;transform:translateY(0)}}
@media (prefers-reduced-motion:reduce){.m360 *{animation:none!important;opacity:1!important;transform:none!important;stroke-dashoffset:0!important}}`;

export default function MedicoLogoAnimada({
  width = 200, className, variante = "claro", girando = false, desde = 0, idBase,
}: Props) {
  const tinta = TINTA[variante];
  // Só letras, dígitos, `_` e `-`: o formato do `useId` mudou entre versões do
  // React (`:r0:`, `«r0»`, `_r_0_`), e um caractere fora disso dentro de
  // `url(#…)` quebra a máscara em silêncio — a logo some.
  const gerado = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const uid = idBase ?? gerado;
  const classes = ["m360", girando ? "girando" : "", className ?? ""].filter(Boolean).join(" ");
  const deslocamento = desde > 0
    ? ({ "--m360-dec": `${-Math.round(desde)}ms` } as CSSProperties)
    : undefined;
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="236 294 1392 214"
      width={width}
      className={classes}
      style={deslocamento}
      role="img"
      aria-label="Médico 360"
    >
      <style>{CSS}</style>
<defs>
<linearGradient id={`${uid}-ga`} x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor={tinta} stopOpacity=".22"/><stop offset=".55" stopColor={tinta} stopOpacity=".75"/><stop offset="1" stopColor={tinta} stopOpacity=".95"/></linearGradient>
<mask id={`${uid}-mk1`} className="rv" maskUnits="userSpaceOnUse" x="236" y="340" width="170" height="170"><path className="sw" pathLength="1" d="M 246.9 481 A 128.5 128.5 0 0 0 375.4 352.2"/></mask>
<mask id={`${uid}-mk2`} className="rv" maskUnits="userSpaceOnUse" x="380" y="340" width="170" height="170"><path className="sw sw2" pathLength="1" d="M 391.1 481 A 128.5 128.5 0 0 0 519.6 352.2"/></mask>
</defs>
<g mask={`url(#${uid}-mk1)`}><path fill={`url(#${uid}-ga)`} d="M 359.613281 352.214844 C 359.613281 415.015625 309.070312 466.109375 246.945312 466.109375 L 246.945312 497.878906 C 326.398438 497.878906 391.039062 432.535156 391.039062 352.214844 Z M 359.613281 352.214844"/></g>
<g mask={`url(#${uid}-mk2)`}><path fill={`url(#${uid}-ga)`} d="M 503.78125 352.203125 C 503.78125 403.269531 470.363281 446.589844 424.503906 461.039062 C 413.941406 464.332031 402.75 466.121094 391.117188 466.121094 L 391.117188 497.875 C 402.625 497.875 413.78125 496.496094 424.503906 493.925781 C 487.921875 478.660156 535.222656 420.917969 535.222656 352.203125 Z M 503.78125 352.203125"/></g>
<g fill={tinta}>
<path className="bar b1" d="M 391.027344 352.203125 L 391.027344 497.875 L 391.121094 497.875 C 402.625 497.875 413.785156 496.496094 424.503906 493.925781 L 424.503906 352.203125 Z M 391.027344 352.203125"/>
<path className="bar b2" d="M 535.300781 497.878906 L 568.773438 497.878906 L 568.773438 352.214844 L 535.300781 352.214844 Z M 535.300781 497.878906"/>
<path className="l l1" d="M 655.695312 384.484375 C 634.769531 384.484375 620.066406 397.492188 616.390625 417.570312 L 691.609375 417.570312 C 691.328125 397.210938 677.46875 384.484375 655.695312 384.484375 M 708.859375 480.628906 C 698.960938 488.265625 680.296875 497.878906 654.847656 497.878906 C 611.300781 497.878906 584.152344 466.488281 584.152344 427.75 C 584.152344 388.726562 613.28125 357.335938 654.847656 357.335938 C 699.246094 357.335938 723.847656 388.441406 723.847656 427.464844 C 723.847656 431.140625 723.28125 435.382812 722.433594 439.34375 L 616.957031 439.34375 C 621.480469 458.855469 637.597656 470.449219 657.109375 470.449219 C 676.621094 470.449219 687.367188 463.378906 693.589844 458.289062 Z M 708.859375 480.628906"/>
<path className="acc" d="M 692.761719 336.355469 L 617.882812 344.453125 L 615.238281 329.167969 L 689.304688 316.367188 Z M 692.761719 336.355469"/>
<path className="l l2" d="M 806.414062 470.164062 C 831.863281 470.164062 848.265625 451.21875 848.265625 427.75 C 848.265625 403.996094 831.015625 385.332031 806.414062 385.332031 C 783.511719 385.332031 764.847656 404.277344 764.847656 427.75 C 764.847656 451.21875 783.511719 470.164062 806.414062 470.164062 M 850.246094 477.800781 C 838.652344 490.242188 822.25 497.878906 803.019531 497.878906 C 764.28125 497.878906 733.457031 466.488281 733.457031 427.75 C 733.457031 389.007812 764.28125 357.621094 803.019531 357.621094 C 820.835938 357.621094 835.824219 364.125 847.136719 375.152344 L 847.136719 304.195312 L 878.242188 304.195312 L 878.242188 495.332031 L 851.378906 495.332031 Z M 850.246094 477.800781"/>
<path className="l l3" d="M 907.082031 362.710938 L 938.1875 362.710938 L 938.1875 497.878906 L 907.082031 497.878906 Z M 907.082031 362.710938"/>
<path className="l l4" d="M 1090.890625 462.246094 C 1080.144531 483.457031 1056.957031 497.878906 1028.960938 497.878906 C 988.242188 497.878906 956.851562 467.339844 956.851562 427.75 C 956.851562 388.160156 988.242188 357.621094 1028.960938 357.621094 C 1056.957031 357.621094 1080.144531 372.042969 1090.890625 393.25 L 1065.441406 406.824219 C 1058.652344 394.378906 1045.082031 385.046875 1029.246094 385.046875 C 1006.339844 385.046875 987.675781 403.710938 987.675781 427.75 C 987.675781 451.785156 1006.339844 470.449219 1029.246094 470.449219 C 1045.082031 470.449219 1058.652344 461.117188 1065.441406 448.675781 Z M 1090.890625 462.246094"/>
<path className="l l5" d="M 1169.78125 469.882812 C 1193.820312 469.882812 1211.351562 450.9375 1211.351562 427.464844 C 1211.351562 403.996094 1193.820312 385.050781 1169.78125 385.050781 C 1145.746094 385.050781 1128.214844 403.996094 1128.214844 427.464844 C 1128.214844 450.9375 1145.746094 469.882812 1169.78125 469.882812 M 1170.066406 357.335938 C 1211.632812 357.335938 1242.742188 389.007812 1242.742188 427.75 C 1242.742188 466.488281 1211.632812 497.878906 1170.066406 497.878906 C 1128.214844 497.878906 1097.109375 466.488281 1097.109375 427.75 C 1097.109375 389.007812 1128.214844 357.335938 1170.066406 357.335938"/>
</g>
<g fill="#00D17D">
<path className="dot" d="M 944.105469 325.523438 C 944.105469 337.304688 934.554688 346.851562 922.777344 346.851562 C 910.996094 346.851562 901.445312 337.304688 901.445312 325.523438 C 901.445312 313.742188 910.996094 304.195312 922.777344 304.195312 C 934.554688 304.195312 944.105469 313.742188 944.105469 325.523438"/>
<path className="n n1" d="M 1281.8125 457.109375 C 1284.710938 465.578125 1294.511719 474.933594 1310.550781 474.933594 C 1327.703125 474.933594 1336.617188 465.132812 1336.617188 452.433594 C 1336.617188 439.511719 1323.695312 429.265625 1303.644531 429.265625 L 1295.402344 429.265625 L 1295.402344 408.769531 L 1303.644531 408.769531 C 1322.582031 408.769531 1333.496094 398.523438 1333.496094 386.9375 C 1333.496094 376.246094 1326.367188 367.78125 1310.105469 367.78125 C 1296.738281 367.78125 1287.828125 375.128906 1284.933594 383.816406 L 1262.210938 374.460938 C 1267.332031 359.535156 1283.820312 345.054688 1311.664062 345.054688 C 1340.625 345.054688 1358.449219 362.433594 1358.449219 384.488281 C 1358.449219 400.972656 1348.867188 411.441406 1336.390625 417.679688 C 1350.875 423.25 1362.457031 434.164062 1362.457031 454.4375 C 1362.457031 478.941406 1342.183594 497.878906 1310.773438 497.878906 C 1282.925781 497.878906 1264.660156 484.734375 1258.421875 465.355469 Z M 1281.8125 457.109375"/>
<path className="n n2" d="M 1431.734375 475.378906 C 1448.667969 475.378906 1461.808594 463.128906 1461.808594 447.53125 C 1461.808594 431.492188 1448.667969 419.238281 1431.734375 419.238281 C 1415.027344 419.238281 1401.4375 431.714844 1401.4375 447.53125 C 1401.4375 462.902344 1414.804688 475.378906 1431.734375 475.378906 M 1449.78125 348.175781 L 1421.933594 397.851562 C 1425.277344 397.183594 1428.394531 396.738281 1431.957031 396.738281 C 1463.59375 396.738281 1486.761719 418.792969 1486.761719 447.53125 C 1486.761719 475.824219 1463.59375 497.878906 1431.957031 497.878906 C 1400.101562 497.878906 1376.933594 475.378906 1376.933594 447.53125 C 1376.933594 438.398438 1379.605469 430.15625 1383.617188 422.804688 L 1424.160156 348.175781 Z M 1449.78125 348.175781"/>
<path className="n n3" d="M 1559.160156 474.488281 C 1579.878906 474.488281 1591.238281 455.550781 1591.238281 421.46875 C 1591.238281 387.382812 1579.878906 368.445312 1559.160156 368.445312 C 1538.664062 368.445312 1527.082031 387.382812 1527.082031 421.46875 C 1527.082031 455.550781 1538.664062 474.488281 1559.160156 474.488281 M 1559.160156 345.054688 C 1591.683594 345.054688 1616.414062 369.339844 1616.414062 421.46875 C 1616.414062 473.597656 1591.683594 497.878906 1559.160156 497.878906 C 1526.859375 497.878906 1501.90625 473.597656 1501.90625 421.46875 C 1501.90625 369.339844 1526.859375 345.054688 1559.160156 345.054688"/>
</g>
    </svg>
  );
}
