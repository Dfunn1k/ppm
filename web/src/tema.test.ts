// El tema de styles.css contra design-system/tokens.json (auditoría 21-dic). El oscuro está escrito dos
// veces (por el sistema y elegido en Apariencia) y cada acento en claro y en oscuro: esta prueba cuida
// que las copias no se separen y que cada color diga lo mismo que el sistema de diseño.
import { readFileSync } from "node:fs";
import { join } from "node:path";

type Vars = Record<string, string>;

const css = readFileSync(join(process.cwd(), "src/styles.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const tokens = (JSON.parse(readFileSync(join(process.cwd(), "../design-system/tokens.json"), "utf8")) as {
  color: { tokens: { name: string; value: string | { light: string; dark: string } }[] };
}).color.tokens;

/** Las reglas de un pedazo de CSS: [selector, cuerpo], entrando a los @media. */
function rules(text: string, media = ""): [string, string, string][] {
  const out: [string, string, string][] = [];
  let i = 0;
  while (i < text.length) {
    const open = text.indexOf("{", i);
    if (open < 0) break;
    const head = text.slice(i, open).trim().split(";").at(-1)!.trim();
    let depth = 1, j = open + 1;
    while (depth && j < text.length) { if (text[j] === "{") depth++; else if (text[j] === "}") depth--; j++; }
    const body = text.slice(open + 1, j - 1);
    if (head.startsWith("@media")) out.push(...rules(body, head));
    else out.push([media, head, body]);
    i = j;
  }
  return out;
}

const all = rules(css);
const vars = (body: string): Vars =>
  Object.fromEntries([...body.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1]!, m[2]!.trim().replace(/\s+/g, "")]));
/** Lo que declaran juntas las reglas con ese selector (y ese @media). */
function declared(selector: string, media = ""): Vars {
  return Object.assign({}, ...all.filter(([m, s]) => m === media && s.split(",").map((x) => x.trim()).includes(selector)).map(([, , b]) => vars(b)));
}

const DARK_MEDIA = "@media (prefers-color-scheme: dark)";
const SYS = ':root:not([data-theme="light"])';
const FORCED = ':root[data-theme="dark"]';
const ACCENTS = ["tinta", "trigo", "morado", "azul"];

test("el oscuro por sistema y el oscuro elegido dicen lo mismo, también en cada acento", () => {
  expect(declared(SYS, DARK_MEDIA)).toEqual(declared(FORCED));
  for (const a of ACCENTS) expect(declared(`${SYS}[data-accent="${a}"]`, DARK_MEDIA)).toEqual(declared(`${FORCED}[data-accent="${a}"]`));
});

test("cada color de tokens.json está en styles.css con el mismo valor, en claro y en oscuro", () => {
  const light = { ...declared(":root") };
  const dark = { ...light, ...declared(SYS, DARK_MEDIA) };
  // Los acentos viven en sus reglas: acento-trigo es --primary con data-accent="trigo", y así
  const roles: Record<string, string> = { "": "--primary", "-on": "--primary-foreground", "-suave": "--secondary", "-suave-on": "--secondary-foreground", "-texto": "--primary-strong" };
  const lightAccent = (a: string) => ({ ...light, ...declared(`:root[data-accent="${a}"]`) });
  const darkAccent = (a: string) => ({ ...dark, ...declared(`${SYS}[data-accent="${a}"]`, DARK_MEDIA) });
  const norm = (v: string) => v.replace(/\s+/g, "").toLowerCase();
  const wrong: string[] = [];
  for (const t of tokens) {
    const v = typeof t.value === "string" ? { light: t.value, dark: t.value } : t.value;
    const accent = /^acento-(tinta|trigo|morado|azul)(.*)$/.exec(t.name);
    for (const mode of ["light", "dark"] as const) {
      const want = v[mode];
      if (!want || want.startsWith("{")) continue;   // una referencia a otro token
      const have = accent
        ? (mode === "light" ? lightAccent(accent[1]!) : darkAccent(accent[1]!))[roles[accent[2]!]!]
        : (mode === "light" ? light : dark)[`--${t.name}`];
      if (have === undefined || norm(have) !== norm(want)) wrong.push(`${t.name} (${mode}): tokens ${want}, css ${have ?? "no está"}`);
    }
  }
  expect(wrong).toEqual([]);
});
