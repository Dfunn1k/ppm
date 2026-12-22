// Los íconos que no trae la fuente de PPM (index.html, con los de la interfaz): los que la persona eligió
// para sus categorías y cuentas, y en el selector el catálogo completo. Se piden a Google, estáticos y
// solo los que faltan; se dibujan con la clase icon-extra (components/Icon.tsx).
import ui from "@/data/ui-icons.json";

import { iconFontUrl } from "./iconFontUrl";

let full = false;
let link: HTMLLinkElement | null = null;

function setHref(href: string) {
  if (!link) {
    link = Object.assign(document.createElement("link"), { rel: "stylesheet", id: "icon-font-extra" });
    document.head.append(link);
  }
  if (link.href !== href) link.href = href;
}

/** Pide a Google los íconos de la persona que la fuente de PPM no trae (si hay alguno). */
export function applyIconsOf(icons: string[] | undefined) {
  if (!icons || full) return;
  const missing = icons.filter((i) => !(ui as string[]).includes(i));
  if (missing.length) setHref(iconFontUrl(missing));
}

/** El selector: la fuente con todos los íconos de Material Symbols (solo se descarga aquí). */
export function loadFullIconFont() {
  full = true;
  setHref(iconFontUrl(null));
}
