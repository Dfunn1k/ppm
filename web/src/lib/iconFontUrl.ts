// Las URL de Google Fonts para Material Symbols Rounded con solo esos íconos (icon_names, que Google
// pide en orden alfabético). Siempre estática: el grosor, el relleno y el tamaño óptico van fijos, así la
// fuente pesa la cuarta parte que la variable (26 KB contra 92 KB los de la interfaz, auditoría 21-dic).
// - La normal: sin relleno y tamaño óptico 20 (como se dibujaban todos los íconos).
// - La rellena (Icon fill): con relleno y tamaño óptico 24.
// Los de la interfaz PPM los sirve desde sus archivos (vite.config.ts); de Google solo se piden los que
// la persona eligió para sus categorías y, en el selector, el catálogo completo (sin lista).
const AXES = { normal: "20,400,0,0", fill: "24,400,1,0" } as const;

export function iconFontUrl(icons: string[] | null, fill = false): string {
  const base = `https://fonts.googleapis.com/css2?family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@${AXES[fill ? "fill" : "normal"]}`;
  if (icons === null) return `${base}&display=block`;
  return `${base}&icon_names=${[...new Set(icons)].sort().join(",")}&display=block`;
}
