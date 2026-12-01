// Un interruptor suelto, con su nombre para el lector de pantalla. Para una fila con título y ayuda que
// se lea en una sola parada, usa SwitchRow (ui.tsx).
export function Switch({ on, label, onClick }: { on: boolean; label: string; onClick: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} onClick={onClick}
      className={`hit-area h-6.5 w-11 flex-none rounded-full transition-colors ${on ? "bg-primary" : "bg-input-line/50"}`}>
      <span className={`absolute top-0.75 left-0.75 size-5 rounded-full bg-card shadow-sm transition-transform ${on ? "translate-x-4.5" : ""}`} />
    </button>
  );
}
