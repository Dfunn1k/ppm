// Lo que las pantallas le piden a la API, con TanStack Query. Ninguna pantalla llama a `api` directo.
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { api } from "./client";
import type { components } from "./schema";

export type Me = components["schemas"]["MeOut"];
export type Catalog = components["schemas"]["CatalogOut"];
type SignupIn = components["schemas"]["SignupIn"];
type LoginIn = components["schemas"]["LoginIn"];
type SetupIn = components["schemas"]["SetupIn"];
type ResetConfirmIn = components["schemas"]["ResetConfirmIn"];

/** Un error de la API con su código HTTP y el mensaje que la API ya escribió para la persona. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

function fail(response: Response, error: unknown): never {
  const detail =
    typeof error === "object" && error !== null && "detail" in error && typeof error.detail === "string"
      ? error.detail
      : response.status === 422
        ? "Revisa los datos: alguno no tiene el formato esperado."
        : "Algo salió mal. Intenta otra vez en un momento.";
  throw new ApiError(response.status, detail);
}

const ME = ["me"] as const;

/** El /me que index.html pidió al abrir la página (window.__ppmMe), una sola vez. Si falló o no es
 *  una respuesta clara (200 o 401), se pide de nuevo como siempre. */
async function takeEarlyMe(): Promise<{ me: Me | null } | null> {
  const w = window as { __ppmMe?: Promise<Response | null> };
  const early = w.__ppmMe;
  if (!early) return null;
  delete w.__ppmMe;
  const res = await early;
  if (res?.status === 401) return { me: null };
  if (res?.ok) { try { return { me: (await res.json()) as Me }; } catch { return null; } }
  return null;
}

/** Quién está conectado; `null` si no hay sesión. */
export function useMe() {
  return useQuery({
    queryKey: ME,
    queryFn: async (): Promise<Me | null> => {
      // La primera vez: el pedido que index.html hizo antes de que bajara la app (auditoría 21-dic)
      const early = await takeEarlyMe();
      if (early) return early.me;
      const { data, error, response } = await api.GET("/me");
      if (response.status === 401) return null;
      if (!data) fail(response, error);
      return data;
    },
    staleTime: 60_000,
  });
}

export function useCatalog() {
  return useQuery({
    queryKey: ["catalog"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/catalog");
      if (!data) fail(response, error);
      return data;
    },
    staleTime: Infinity,
  });
}

/** Las formas de entrar: el botón de Google aparece solo si el servidor tiene su cliente. */
export function useProviders() {
  return useQuery({
    queryKey: ["providers"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/auth/providers");
      if (!data) fail(response, error);
      return data;
    },
    staleTime: Infinity,
  });
}

/** Volviendo de Google con un correo que ya tiene cuenta: cuál espera unirse (null si venció). */
export function useGooglePending() {
  return useQuery({
    queryKey: ["google-pending"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/auth/google/pending");
      if (response.status === 404) return null;
      if (!data) fail(response, error);
      return data;
    },
    retry: false,
  });
}

export function useGooglePendingConfirm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (password: string) => {
      const { data, error, response } = await api.POST("/auth/google/pending", { body: { password } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (me) => qc.setQueryData(ME, me),
  });
}

/** La página de privacidad (pública): el correo de contacto del servidor. */
export function usePrivacy() {
  return useQuery({
    queryKey: ["privacy"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/privacy");
      if (!data) fail(response, error);
      return data;
    },
    staleTime: Infinity,
  });
}

/** Eliminar mi cuenta: lo que se va (cuentas, movimientos, adjuntos, recurrentes). */
export function useDeletion() {
  return useQuery({
    queryKey: ["deletion"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/me/deletion");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Exportar mis datos: lo que va en el ZIP y cuánto pesan los adjuntos. */
export function useExportSummary() {
  return useQuery({
    queryKey: ["export"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/me/export");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Arma el ZIP en el servidor y lo descarga: datos.json, csv/ y, si se pide, adjuntos/. */
export function useExportZip() {
  return useMutation({
    mutationFn: async (attachments: boolean) => {
      const { data, error, response } = await api.GET("/me/export/zip", {
        params: { query: { attachments } }, parseAs: "blob",
      });
      if (!data) fail(response, error);
      const name = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1] ?? "ppm.zip";
      const url = URL.createObjectURL(data as Blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: name });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      return { name, size: (data as Blob).size };
    },
  });
}

/** Elimina la cuenta: con la contraseña o, sin ella (Google), con el correo. Se va todo, también la sesión. */
export function useDeleteAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (confirm: { password: string } | { email: string }) => {
      const { error, response } = await api.POST("/me/delete", { body: confirm });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => {
      qc.clear();
      qc.setQueryData(ME, null);
    },
  });
}

export function useGoogleUnlink() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.DELETE("/auth/google");
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ME }),
  });
}

export function useSignup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SignupIn) => {
      const { data, error, response } = await api.POST("/auth/signup", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (me) => qc.setQueryData(ME, me),
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: LoginIn) => {
      const { data, error, response } = await api.POST("/auth/login", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (me) => qc.setQueryData(ME, me),
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.POST("/auth/logout");
      if (!response.ok && response.status !== 401) fail(response, error);
    },
    onSuccess: () => {
      qc.clear();
      qc.setQueryData(ME, null);
    },
  });
}

/** «Guardar y empezar»: configura la cuenta, pone el saldo del efectivo y crea los bancos del paso 3.
 *  Devuelve los problemas que hubo después de configurar (la cuenta ya quedó lista igual). */
export function useFinishSetup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ setup, cash, banks }: { setup: SetupIn; cash: string | null; banks: components["schemas"]["BankIn"][] }) => {
      const done = await api.POST("/me/setup", { body: setup });
      if (!done.data) fail(done.response, done.error);
      const problems: string[] = [];
      if (cash) {
        const list = await api.GET("/accounts");
        const efectivo = list.data?.have.find((a) => a.kind === "cash");
        const r = efectivo
          ? await api.PUT("/accounts/{account_id}/opening", { params: { path: { account_id: efectivo.id } }, body: { amount: cash } })
          : null;
        if (!r?.data) problems.push("No pudimos guardar el saldo de tu efectivo.");
      }
      for (const bank of banks) {
        const r = await api.POST("/accounts/bank", { body: bank });
        if (!r.data) {
          const detail = r.error && typeof r.error.detail === "string" ? r.error.detail : "revisa sus datos";
          problems.push(`No pudimos crear «${bank.name}»: ${detail}.`);
        }
      }
      return { me: done.data, problems };
    },
    onSuccess: ({ me }) => {
      qc.setQueryData(ME, me);
      return qc.invalidateQueries({ queryKey: ["accounts"] });
    },
  });
}

export function useRequestReset() {
  return useMutation({
    mutationFn: async (email: string) => {
      const { error, response } = await api.POST("/auth/password-reset", { body: { email } });
      if (!response.ok) fail(response, error);
    },
  });
}

export function useConfirmReset() {
  return useMutation({
    mutationFn: async (body: ResetConfirmIn) => {
      const { error, response } = await api.POST("/auth/password-reset/confirm", { body });
      if (!response.ok) fail(response, error);
    },
  });
}

// --- Cuentas ------------------------------------------------------------------------------------

export type Overview = components["schemas"]["OverviewOut"];
export type AccountRow = components["schemas"]["AccountRowOut"];
export type AccountDetail = components["schemas"]["AccountDetailOut"];
export type Partner = components["schemas"]["PartnerOut"];
export type CashIn = components["schemas"]["CashIn"];
export type BankIn = components["schemas"]["BankIn"];
type OpeningIn = components["schemas"]["OpeningIn"];
type AccountPatch = components["schemas"]["AccountPatch"];
type CustodyIn = components["schemas"]["CustodyIn"];

const ACCOUNTS = ["accounts"] as const;

export function useAccounts(enabled = true) {
  return useQuery({
    enabled,
    queryKey: ACCOUNTS,
    queryFn: async () => {
      const { data, error, response } = await api.GET("/accounts");
      if (!data) fail(response, error);
      return data;
    },
  });
}

async function getAccount(id: number) {
  const { data, error, response } = await api.GET("/accounts/{account_id}", { params: { path: { account_id: id } } });
  if (!data) fail(response, error);
  return data;
}

export function useAccount(id: number, enabled = true) {
  return useQuery({ enabled, queryKey: [...ACCOUNTS, id], queryFn: () => getAccount(id) });
}

/** Varias cuentas con sus movimientos a la vez (los widgets Una cuenta del Inicio). */
export function useAccountDetails(ids: number[]) {
  return useQueries({
    queries: ids.map((id) => ({ queryKey: [...ACCOUNTS, id], queryFn: () => getAccount(id) })),
    combine: (rs) => ({ isPending: rs.some((r) => r.isPending) }),
  });
}

/** Después de cambiar una cuenta, la lista y su detalle se vuelven a pedir. */
function useAccountsChanged() {
  const qc = useQueryClient();
  return (detail?: AccountDetail) => {
    if (detail) qc.setQueryData([...ACCOUNTS, detail.account.id], detail);
    return qc.invalidateQueries({ queryKey: ACCOUNTS });
  };
}

export function useCreateCash() {
  const changed = useAccountsChanged();
  return useMutation({
    mutationFn: async (body: CashIn) => {
      const { data, error, response } = await api.POST("/accounts/cash", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useCreateBank() {
  const changed = useAccountsChanged();
  return useMutation({
    mutationFn: async (body: BankIn) => {
      const { data, error, response } = await api.POST("/accounts/bank", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useSetOpening(id: number) {
  const changed = useAccountsChanged();
  return useMutation({
    mutationFn: async (body: OpeningIn) => {
      const { data, error, response } = await api.PUT("/accounts/{account_id}/opening", {
        params: { path: { account_id: id } },
        body,
      });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useUpdateAccount(id: number) {
  const changed = useAccountsChanged();
  return useMutation({
    mutationFn: async (body: AccountPatch) => {
      const { data, error, response } = await api.PATCH("/accounts/{account_id}", {
        params: { path: { account_id: id } },
        body,
      });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useArchiveAccount(id: number) {
  const changed = useAccountsChanged();
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.POST("/accounts/{account_id}/archive", {
        params: { path: { account_id: id } },
      });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

export function usePartners() {
  return useQuery({
    queryKey: ["partners"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/partners");
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useCreatePartner() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: string | PartnerIn) => {
      const body = typeof input === "string" ? { name: input } : input;
      const { data, error, response } = await api.POST("/partners", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners"] }),
  });
}

// --- Personas (C6) ------------------------------------------------------------------------------

export type PartnersOverview = components["schemas"]["PartnersOverviewOut"];
export type PartnerRow = components["schemas"]["PartnerRowOut"];
export type PartnerDetail = components["schemas"]["PartnerDetailOut"];
export type OpenItem = components["schemas"]["OpenItemOut"];
type PartnerIn = components["schemas"]["PartnerIn"];
type PartnerPatch = components["schemas"]["PartnerPatch"];

export function usePartnersOverview() {
  return useQuery({
    queryKey: ["partners", "overview"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/partners/overview");
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function usePartner(id: number) {
  return useQuery({
    queryKey: ["partners", id],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/partners/{partner_id}", { params: { path: { partner_id: id } } });
      if (!data) fail(response, error);
      return data;
    },
    enabled: id > 0,
  });
}

export function useUpdatePartner(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: PartnerPatch) => {
      const { error, response } = await api.PATCH("/partners/{partner_id}", { params: { path: { partner_id: id } }, body });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["partners"] }),
  });
}

type PartnerOpeningIn = components["schemas"]["PartnerOpeningIn"];

/** «Ya me debía» o «Ya le debía»: el saldo inicial con una persona. */
export function usePartnerOpening(id: number) {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (body: PartnerOpeningIn) => {
      const { data, error, response } = await api.POST("/partners/{partner_id}/opening", { params: { path: { partner_id: id } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => changed(),
  });
}

/** Corregir lo que había con una persona antes de PPM, en el mismo movimiento. */
export function useEditOpening(moveId: number) {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (body: components["schemas"]["PartnerOpeningEditIn"]) => {
      const { error, response } = await api.PUT("/moves/{move_id}/opening", { params: { path: { move_id: moveId } }, body });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

/** Compensar o dar por perdido: es un movimiento más, y cambia saldos y listas. */
export function usePartnerAction(id: number, action: "offset" | "write-off") {
  const changed = useMovesChanged();
  return useMutation({
    // Dar por perdido: con `debtLineIds`, solo esas deudas; sin ellas, todo lo que te debe
    mutationFn: async (debtLineIds?: number[]) => {
      const opts = { params: { path: { partner_id: id } } };
      const { data, error, response } = action === "offset"
        ? await api.POST("/partners/{partner_id}/offset", opts)
        : await api.POST("/partners/{partner_id}/write-off", { ...opts, body: { debt_line_ids: debtLineIds ?? null } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => changed(),
  });
}

export function useAddCustody() {
  const changed = useAccountsChanged();
  return useMutation({
    mutationFn: async (body: CustodyIn) => {
      const { error, response } = await api.POST("/custody", { body });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

// --- Movimientos --------------------------------------------------------------------------------

export type MoveIn = components["schemas"]["MoveIn"];
export type MoveDetail = components["schemas"]["MoveDetailOut"];
export type MoveSummary = components["schemas"]["MoveSummaryOut"];
export type Month = components["schemas"]["MonthOut"];
export type Category = components["schemas"]["CategoryOut"];
export type Categories = components["schemas"]["CategoriesOut"];
export type MonthFilters = {
  month: string;
  account_id?: number;
  category_id?: number;
  kind?: MoveSummary["kind"];
  q?: string;
  pending?: boolean;
  tag_id?: number;
  app?: boolean;   // solo lo que anotó una app (Claude)
};

const MOVES = ["moves"] as const;

export function useCategories(kind: "expense" | "income", enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["categories", kind],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/categories", { params: { query: { kind } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export type CategoryIn = components["schemas"]["CategoryIn"];

export function useCreateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CategoryIn) => {
      const { data, error, response } = await api.POST("/categories", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["categories"] }),
  });
}

export type ManualAccount = components["schemas"]["ManualAccountOut"];

export function useManualAccounts() {
  return useQuery({
    queryKey: [...ACCOUNTS, "manual"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/manual-accounts");
      if (!data) fail(response, error);
      return data;
    },
  });
}

async function getMonth(filters: MonthFilters) {
  const { data, error, response } = await api.GET("/moves", { params: { query: filters } });
  if (!data) fail(response, error);
  return data;
}

export function useMonth(filters: MonthFilters, enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...MOVES, "month", filters],
    queryFn: () => getMonth(filters),
    placeholderData: (previous) => previous,   // al filtrar, se queda lo anterior mientras llega lo nuevo
  });
}

/** Los movimientos del mes de varias categorías a la vez (los widgets Una categoría del Inicio). */
export function useMonths(list: MonthFilters[]) {
  return useQueries({
    queries: list.map((filters) => ({ queryKey: [...MOVES, "month", filters], queryFn: () => getMonth(filters) })),
    combine: (rs) => ({ isPending: rs.some((r) => r.isPending) }),
  });
}

export function useMove(id: number) {
  return useQuery({
    queryKey: [...MOVES, id],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/moves/{move_id}", { params: { path: { move_id: id } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Un movimiento cambia saldos, listas y las categorías más usadas: todo se vuelve a pedir. */
function useMovesChanged() {
  const qc = useQueryClient();
  /** `gone`: movimientos que dejaron de existir. No se vuelven a pedir: la pantalla que los muestra está por irse
   *  al nuevo, y mientras tanto diría que no lo encuentra. */
  return (detail?: MoveDetail, gone?: Set<number>) => {
    if (detail) qc.setQueryData([...MOVES, detail.summary.id], detail);
    return Promise.all([
      qc.invalidateQueries({ queryKey: MOVES, predicate: (q) => !gone?.has(q.queryKey[1] as number) }),
      qc.invalidateQueries({ queryKey: ACCOUNTS }),
      qc.invalidateQueries({ queryKey: ["categories"] }),
      qc.invalidateQueries({ queryKey: ["partners"] }),
      qc.invalidateQueries({ queryKey: ["home"] }),
      qc.invalidateQueries({ queryKey: ["cards"] }),
      qc.invalidateQueries({ queryKey: PENDING }),
    ]);
  };
}

export function useSaveMove(id?: number) {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (body: MoveIn) => {
      const { data, error, response } = id
        ? await api.PUT("/moves/{move_id}", { params: { path: { move_id: id } }, body })
        : await api.POST("/moves", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => changed(d),
  });
}

export function useSetMoveState(id: number) {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (pending: boolean) => {
      const { data, error, response } = await api.POST("/moves/{move_id}/state", {
        params: { path: { move_id: id } },
        body: { pending },
      });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => changed(d),
  });
}

/** Cancelar las cuotas que faltan de una compra: lo devolví, o pagué lo que faltaba (y desde qué cuenta). */
export function useCancelPlan(planId: number) {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (body: components["schemas"]["CancelPlanIn"]) => {
      const { data, error, response } = await api.POST("/plans/{plan_id}/cancel", { params: { path: { plan_id: planId } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => changed(d),
  });
}

/** Pago dirigido a las cuotas: un pago a la tarjeta para esta compra (como «Dirigir Pago» del BCP). */
export function usePrepayPlan(planId: number) {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (body: components["schemas"]["PrepayPlanIn"]) => {
      const { data, error, response } = await api.POST("/plans/{plan_id}/prepay", { params: { path: { plan_id: planId } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => changed(d),
  });
}

/** Cancelar lo que falta de un movimiento repartido en el tiempo: con lo que te devolvieron (o devolviste). */
export function useCancelDeferral(moveId: number) {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (body: components["schemas"]["CancelDeferralIn"]) => {
      const { data, error, response } = await api.POST("/moves/{move_id}/deferral/cancel", { params: { path: { move_id: moveId } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => changed(d),
  });
}

export function useDeleteMove(id: number) {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.DELETE("/moves/{move_id}", { params: { path: { move_id: id } } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => {
      qc.removeQueries({ queryKey: [...MOVES, id] });
      return changed();
    },
  });
}

/** La fecha de vencimiento de una deuda: ponerla o quitarla (en una parte de cuotas, vuelve a la de la tarjeta). */
export function useSetMaturity() {
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async ({ lineId, date }: { lineId: number; date: string | null }) => {
      const { error, response } = await api.PUT("/move-lines/{line_id}/maturity", {
        params: { path: { line_id: lineId } },
        body: { date },
      });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

// --- Tarjetas ------------------------------------------------------------------------------------

export type CardDetail = components["schemas"]["CardDetailOut"];
export type CardIn = components["schemas"]["CardIn"];
type CardPatch = components["schemas"]["CardPatch"];
type DueDateIn = components["schemas"]["DueDateIn"];
type InstallmentsIn = components["schemas"]["InstallmentsIn"];

const CARDS = ["cards"] as const;

/** Corregir lo que tocaba pagar al empezar, en una moneda (se queda en su fecha). */
export function useSetCardOpening(id: number) {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  // Corregirlo lo registra de nuevo: el de antes ya no existe (con dos monedas, se guarda una y después la otra)
  const gone = useRef(new Set<number>());
  return useMutation({
    mutationFn: async (body: { currency: string; amount: string; rate: string | null }) => {
      const { data, error, response } = await api.PUT("/cards/{card_id}/opening", { params: { path: { card_id: id } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => {
      for (const o of qc.getQueryData<CardDetail>([...CARDS, id])?.openings ?? []) {
        if (!d.openings.some((n) => n.move_id === o.move_id)) gone.current.add(o.move_id);
      }
      qc.setQueryData([...CARDS, id], d);
      return changed(undefined, gone.current);
    },
  });
}

export function useCard(id: number) {
  return useQuery({
    queryKey: [...CARDS, id],
    queryFn: () => getCard(id),
  });
}

async function getCard(id: number) {
  const { data, error, response } = await api.GET("/cards/{card_id}", { params: { path: { card_id: id } } });
  if (!data) fail(response, error);
  return data;
}

/** Varias tarjetas con su línea (Mis tarjetas del Inicio): comparten la caché de useCard. */
export function useCards(ids: number[]) {
  return useQueries({
    queries: ids.map((id) => ({ queryKey: [...CARDS, id], queryFn: () => getCard(id) })),
    combine: (rs) => ({ data: rs.flatMap((r) => (r.data ? [r.data] : [])), isPending: rs.some((r) => r.isPending) }),
  });
}

/** Una tarjeta que cambia cambia también la lista de cuentas y el Inicio. */
function useCardChanged() {
  const qc = useQueryClient();
  return (detail: CardDetail) => {
    qc.setQueryData([...CARDS, detail.account.id], detail);
    return Promise.all([
      qc.invalidateQueries({ queryKey: ACCOUNTS }),
      qc.invalidateQueries({ queryKey: MOVES }),
      qc.invalidateQueries({ queryKey: ["home"] }),
      qc.invalidateQueries({ queryKey: PENDING }),
    ]);
  };
}

export function useCreateCard() {
  const changed = useCardChanged();
  return useMutation({
    mutationFn: async (body: CardIn) => {
      const { data, error, response } = await api.POST("/cards", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

/** Un cargo del banco que se repite (desgravamen, membresía): nace como recurrente por confirmar. */
export function useAddBankCharge(id: number) {
  const changed = useCardChanged();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: components["schemas"]["BankChargeIn"]) => {
      const { data, error, response } = await api.POST("/cards/{card_id}/charges", { params: { path: { card_id: id } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => Promise.all([changed(d), qc.invalidateQueries({ queryKey: RECURRING })]),
  });
}

export type Reconciliation = components["schemas"]["ReconciliationOut"];

/** Un estado de cuenta importado: la foto del banco y el ciclo conciliado con PPM. */
export function useReconciliation(id: number, closing: string) {
  return useQuery({
    queryKey: [...CARDS, id, "statement", closing],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/cards/{card_id}/statements/{closing}",
        { params: { path: { card_id: id, closing } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** La cuota del banco es distinta: usarla en la compra, o decir que no es esa compra. */
/** Un cargo del banco que en PPM tiene otro monto: «Cambiarlo» al del banco o «Dejarlo así». */
export function useSettleFee(id: number, closing: string) {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async ({ lineId, useBank }: { lineId: number; useBank: boolean }) => {
      const { data, error, response } = await api.POST("/cards/{card_id}/statements/{closing}/fees/{line_id}",
        { params: { path: { card_id: id, closing, line_id: lineId } }, body: { use_bank: useBank } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => {
      qc.setQueryData([...CARDS, id, "statement", closing], d);
      return changed();
    },
  });
}

export function useBankInstallment(id: number, closing: string) {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async ({ rowId, rejectPlan }: { rowId: number; rejectPlan?: number }) => {
      const path = { card_id: id, closing, row_id: rowId };
      const { data, error, response } = rejectPlan === undefined
        ? await api.POST("/cards/{card_id}/statements/{closing}/installments/{row_id}/use-bank", { params: { path } })
        : await api.POST("/cards/{card_id}/statements/{closing}/installments/{row_id}/reject",
          { params: { path }, body: { plan_id: rejectPlan } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => {
      qc.setQueryData([...CARDS, id, "statement", closing], d);
      return changed();
    },
  });
}

/** Importar el estado de cuenta en PDF: su foto, sus fechas y el capital e interés de sus cuotas. Si el PDF
 *  tiene contraseña y falta o no es esa, falla con 423 (`isLockedPdf`). */
export function useImportCardStatement(id: number) {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  return useMutation({
    gcTime: 0,   // la contraseña del PDF no se queda en la memoria de la app al salir de la pantalla
    mutationFn: async ({ file, password }: { file: File; password?: string }) => {
      const form = new FormData();
      form.append("file", file, file.name);
      if (password) form.append("password", password);
      const { data, error, response } = await api.POST("/cards/{card_id}/statements", {
        params: { path: { card_id: id } },
        body: form as never,
        bodySerializer: (b) => b as unknown as FormData,
      });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (d) => {
      qc.setQueryData([...CARDS, id, "statement", d.closing_date], d);
      return changed();
    },
  });
}

export const isLockedPdf = (e: unknown) => e instanceof ApiError && e.status === 423;

/** El tipo de cambio del ciclo abierto, escrito a mano (o null: el de venta del día). */
export function useCardRate(id: number) {
  const changed = useCardChanged();
  return useMutation({
    mutationFn: async ({ currency, rate }: { currency: string; rate: string | null }) => {
      const { data, error, response } = await api.PUT("/cards/{card_id}/rates/{currency}",
        { params: { path: { card_id: id, currency } }, body: { rate } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useUpdateCard(id: number) {
  const changed = useCardChanged();
  return useMutation({
    mutationFn: async (body: CardPatch) => {
      const { data, error, response } = await api.PATCH("/cards/{card_id}", { params: { path: { card_id: id } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useCardDueDate(id: number) {
  const changed = useCardChanged();
  return useMutation({
    mutationFn: async (body: DueDateIn) => {
      const { data, error, response } = await api.PUT("/cards/{card_id}/due-date", { params: { path: { card_id: id } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useCardInstallments(id: number) {
  const changed = useCardChanged();
  return useMutation({
    mutationFn: async (body: InstallmentsIn) => {
      const { data, error, response } = await api.POST("/cards/{card_id}/installments", { params: { path: { card_id: id } }, body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

// --- Importar extracto y Por clasificar ------------------------------------------------------------

export type ImportResult = components["schemas"]["ImportOut"];
export type ImportMapping = components["schemas"]["MappingOut"];
export type StatementRow = components["schemas"]["StatementRowOut"];
export type StatementDetail = components["schemas"]["StatementDetailOut"];
export type Unclassified = components["schemas"]["UnclassifiedOut"];
export type ClassifyIn = components["schemas"]["ClassifyIn"];

/** Lo que se manda con el archivo: el mapeo elegido (si no, el recordado o el adivinado) y el saldo del banco. */
export type ImportForm = {
  file: File;
  mapping?: ImportMapping | null;
  balance_end?: string | null;
};

const STATEMENTS = ["statements"] as const;
const UNCLASSIFIED = ["unclassified"] as const;

/** El archivo va como multipart; openapi-fetch lo deja pasar tal cual con este serializador. */
function importBody(f: ImportForm): FormData {
  const form = new FormData();
  form.append("file", f.file, f.file.name);
  if (f.mapping) {
    form.append("header_row", String(f.mapping.header_row));
    form.append("date_format", f.mapping.date_format);
    form.append("decimal_separator", f.mapping.decimal_separator);
    form.append("columns", JSON.stringify(f.mapping.columns));
  }
  if (f.balance_end) form.append("balance_end", f.balance_end);
  return form;
}

/** Leer el extracto y decir qué pasaría, sin guardar nada. */
export function useImportPreview(accountId: number) {
  return useMutation({
    mutationFn: async (f: ImportForm) => {
      const { data, error, response } = await api.POST("/accounts/{account_id}/statements/preview", {
        params: { path: { account_id: accountId } },
        body: importBody(f) as never,
        bodySerializer: (b) => b as unknown as FormData,
      });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useImportStatement(accountId: number) {
  const changed = useMovesChanged();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (f: ImportForm) => {
      const { data, error, response } = await api.POST("/accounts/{account_id}/statements", {
        params: { path: { account_id: accountId } },
        body: importBody(f) as never,
        bodySerializer: (b) => b as unknown as FormData,
      });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => Promise.all([changed(), qc.invalidateQueries({ queryKey: STATEMENTS }), qc.invalidateQueries({ queryKey: UNCLASSIFIED })]),
  });
}

export function useStatements(accountId: number) {
  return useQuery({
    queryKey: [...STATEMENTS, "account", accountId],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/accounts/{account_id}/statements", {
        params: { path: { account_id: accountId } },
      });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useStatement(id: number) {
  return useQuery({
    queryKey: [...STATEMENTS, id],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/statements/{statement_id}", {
        params: { path: { statement_id: id } },
      });
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Dónde se descarga el archivo original: un enlace del mismo origen, con la cookie de sesión. */
export function statementFileUrl(id: number) {
  return `${window.location.origin}/api/statements/${id}/file`;
}

export function useUndoStatement(id: number) {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.DELETE("/statements/{statement_id}", {
        params: { path: { statement_id: id } },
      });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => {
      qc.removeQueries({ queryKey: [...STATEMENTS, id] });
      return Promise.all([changed(), qc.invalidateQueries({ queryKey: STATEMENTS }), qc.invalidateQueries({ queryKey: UNCLASSIFIED })]);
    },
  });
}

/** La bandeja: lo traído del banco que falta clasificar (de una cuenta o de todas). */
export function useUnclassified(accountId?: number, enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...UNCLASSIFIED, accountId ?? "all"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/unclassified", {
        params: { query: accountId ? { account_id: accountId } : {} },
      });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useClassify() {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (body: ClassifyIn) => {
      const { error, response } = await api.POST("/unclassified/classify", { body });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => Promise.all([changed(), qc.invalidateQueries({ queryKey: UNCLASSIFIED }), qc.invalidateQueries({ queryKey: STATEMENTS })]),
  });
}

// --- Inicio, Mi cuenta y Apariencia -------------------------------------------------------------

export type Home = components["schemas"]["HomeOut"];
type MePatch = components["schemas"]["MePatch"];

export function useHome(month: string) {
  return useQuery({
    queryKey: ["home", month],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/home", { params: { query: { month } } });
      if (!data) fail(response, error);
      return data;
    },
    placeholderData: (previous) => previous,
  });
}

export type HomeSpending = components["schemas"]["SpendingOut"];

/** El gasto del mes día por día y contra el mes anterior hasta el mismo día (widgets del catálogo). */
export function useHomeSpending(month: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["home", "spending", month],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/home/spending", { params: { query: { month } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export type HomeUpcoming = components["schemas"]["UpcomingListOut"];
export type UpcomingItem = components["schemas"]["UpcomingOut"];
export type Frequent = components["schemas"]["FrequentOut"];
export type HomeShared = components["schemas"]["SharedOut"];

/** Lo que viene entre dos fechas (Lo que viene y el Calendario del Inicio). */
export function useHomeUpcoming(from: string, to: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["home", "upcoming", from, to],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/home/upcoming", { params: { query: { from, to } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Tus gastos de siempre (Registrar rápido). */
export function useHomeFrequent(enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["home", "frequent"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/home/frequent");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Los gastos compartidos del mes y tu parte (Lo compartido). */
export function useHomeShared(month: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["home", "shared", month],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/home/shared", { params: { query: { month } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export type HomeSetup = components["schemas"]["HomeSetupOut"];
type HomeSetupIn = components["schemas"]["HomeSetupIn"];

/** Más › Inicio: las cuentas del Inicio, su orden y la cuenta del +. */
export function useHomeSetup() {
  return useQuery({
    queryKey: ["home-setup"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/home/setup");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Guarda todo Más › Inicio de una vez; se ve al instante. */
export function useSaveHomeSetup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: HomeSetupIn) => {
      const { data, error, response } = await api.PUT("/home/setup", { body });
      if (!data) fail(response, error);
      return data;
    },
    onMutate: (body) => {
      const before = qc.getQueryData<HomeSetup>(["home-setup"]);
      if (before) {
        const byId = new Map(before.accounts.map((a) => [a.id, a]));
        qc.setQueryData<HomeSetup>(["home-setup"], {
          account_id: body.account_id ?? null,
          accounts: body.order.map((id) => ({ ...byId.get(id)!, shown: !(body.hidden ?? []).includes(id) })),
        });
      }
      return { before };
    },
    onError: (_e, _body, ctx) => ctx?.before && qc.setQueryData(["home-setup"], ctx.before),
    onSuccess: (data) => {
      qc.setQueryData(["home-setup"], data);
      return Promise.all([qc.invalidateQueries({ queryKey: ["home"] }), qc.invalidateQueries({ queryKey: ME })]);
    },
  });
}

/** Cambiar nombre, tema o acento: se ve al instante y se guarda en la cuenta. */
export function useUpdateMe() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: MePatch) => {
      const { data, error, response } = await api.PATCH("/me", { body });
      if (!data) fail(response, error);
      return data;
    },
    onMutate: (body) => {
      const before = qc.getQueryData<Me | null>(ME);
      if (before) qc.setQueryData(ME, { ...before, ...Object.fromEntries(Object.entries(body).filter(([, v]) => v != null)) });
      return { before };
    },
    onError: (_e, _body, ctx) => ctx?.before && qc.setQueryData(ME, ctx.before),
    onSuccess: (me, body) => {
      qc.setQueryData(ME, me);
      if (body.notice_days != null) return qc.invalidateQueries({ queryKey: PENDING });   // cambia qué avisos llegan
    },
  });
}

export type MyCurrency = components["schemas"]["MyCurrencyOut"];
const MY_CURRENCIES = ["my-currencies"] as const;

/** Más › Monedas y formato: tus monedas, con sus cuentas y de dónde sale su tipo de cambio. */
export function useMyCurrencies() {
  return useQuery({
    queryKey: MY_CURRENCIES,
    queryFn: async () => {
      const { data, error, response } = await api.GET("/me/currencies");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Agregar o quitar una moneda: cambia la lista y lo que `/me` dice de tus monedas. */
export function useToggleCurrency() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ code, add }: { code: string; add: boolean }) => {
      const { data, error, response } = add
        ? await api.POST("/me/currencies", { body: { currency: code } })
        : await api.DELETE("/me/currencies/{currency}", { params: { path: { currency: code } } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (data) => {
      qc.setQueryData(MY_CURRENCIES, data);
      return qc.invalidateQueries({ queryKey: ME });
    },
  });
}

export function useChangePassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { current_password?: string; new_password: string }) => {
      const { error, response } = await api.POST("/auth/password", { body });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ME });
      qc.invalidateQueries({ queryKey: ["apps"] });   // cambiar la contraseña desconecta las apps
    },
  });
}

export function useLogoutAll() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.POST("/auth/logout-all");
      if (!response.ok && response.status !== 401) fail(response, error);
    },
    onSuccess: () => {
      qc.clear();
      qc.setQueryData(ME, null);
    },
  });
}

// --- Tipo de cambio -----------------------------------------------------------------------------

export type UserRate = components["schemas"]["UserRateOut"];
export type AdminRates = components["schemas"]["AdminRatesOut"];
type RateIn = components["schemas"]["RateIn"];

/** El tipo de tus monedas para un día (hoy si no se dice): el de ese día o el último anterior. */
export function useRates(date?: string) {
  return useQuery({
    queryKey: ["rates", date ?? "hoy"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/rates", { params: { query: date ? { date } : {} } });
      if (!data) fail(response, error);
      return data;
    },
    staleTime: 5 * 60_000,
  });
}

export function useAdminRates() {
  return useQuery({
    queryKey: ["admin-rates"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/admin/rates");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Un tipo nuevo cambia la sugerencia, los saldos y el Inicio de todos. */
function useRatesChanged() {
  const qc = useQueryClient();
  return () => Promise.all(["admin-rates", "rates", "accounts", "home"].map((k) => qc.invalidateQueries({ queryKey: [k] })));
}

export function useSetRate() {
  const changed = useRatesChanged();
  return useMutation({
    mutationFn: async (body: RateIn) => {
      const { data, error, response } = await api.POST("/admin/rates", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

export function useImportSunat() {
  const changed = useRatesChanged();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST("/admin/rates/sunat");
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: changed,
  });
}

// --- Recurrentes (X1) y préstamos de banco (C4) --------------------------------------------------

export type RecurringIn = components["schemas"]["RecurringIn"];
export type RuleIn = components["schemas"]["RuleIn"];
export type RecurringRow = components["schemas"]["RecurringRowOut"];
export type RecurringDetail = components["schemas"]["RecurringDetailOut"];
export type RecurringNext = components["schemas"]["NextOut"];
export type Loan = components["schemas"]["LoanOut"];
export type LoanIn = components["schemas"]["LoanIn"];
export type PayIn = components["schemas"]["PayIn"];

const RECURRING = ["recurring"] as const;

/** Una recurrente o una cuota toca saldos, movimientos y avisos: todo se vuelve a pedir. */
function useRecurringChanged() {
  const qc = useQueryClient();
  const moves = useMovesChanged();
  return () => Promise.all([qc.invalidateQueries({ queryKey: RECURRING }), qc.invalidateQueries({ queryKey: ["loans"] }), moves()]);
}

export function useRecurringList() {
  return useQuery({
    queryKey: [...RECURRING, "list"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/recurring");
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useRecurring(id: number) {
  return useQuery({
    queryKey: [...RECURRING, id],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/recurring/{recurring_id}", { params: { path: { recurring_id: id } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useSaveRecurring(id?: number) {
  const changed = useRecurringChanged();
  return useMutation({
    mutationFn: async (body: RecurringIn) => {
      if (id) {
        const { error, response } = await api.PUT("/recurring/{recurring_id}", { params: { path: { recurring_id: id } }, body });
        if (!response.ok) fail(response, error);
        return id;
      }
      const { data, error, response } = await api.POST("/recurring", { body });
      if (!data) fail(response, error);
      return data.id;
    },
    onSuccess: () => changed(),
  });
}

export function useRecurringState(id: number) {
  const changed = useRecurringChanged();
  return useMutation({
    mutationFn: async (action: "pause" | "resume" | "end" | "restart") => {
      const { error, response } = await api.POST("/recurring/{recurring_id}/state", {
        params: { path: { recurring_id: id } }, body: { action },
      });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

/** Borrar una recurrente terminada: lo que ya registró se queda en Movimientos. */
export function useDeleteRecurring(id: number) {
  const changed = useRecurringChanged();
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.DELETE("/recurring/{recurring_id}", { params: { path: { recurring_id: id } } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

export type OccurrenceChange = { occurrence: string; skip?: boolean; date?: string | null; total?: string | null; reset?: boolean };

export function useOccurrence(id: number) {
  const changed = useRecurringChanged();
  return useMutation({
    mutationFn: async ({ occurrence, reset, skip = false, ...rest }: OccurrenceChange) => {
      const body = { skip, ...rest };
      const params = { path: { recurring_id: id, occurrence } };
      const { error, response } = reset
        ? await api.DELETE("/recurring/{recurring_id}/occurrences/{occurrence}", { params })
        : await api.PUT("/recurring/{recurring_id}/occurrences/{occurrence}", { params, body });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

export function useReminderDone() {
  const changed = useRecurringChanged();
  return useMutation({
    mutationFn: async ({ id, occurrence }: { id: number; occurrence: string }) => {
      const { error, response } = await api.POST("/recurring/{recurring_id}/occurrences/{occurrence}/done", {
        params: { path: { recurring_id: id, occurrence } },
      });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

async function getLoan(id: number) {
  const { data, error, response } = await api.GET("/loans/{account_id}", { params: { path: { account_id: id } } });
  if (!data) fail(response, error);
  return data;
}

export function useLoan(id: number) {
  return useQuery({ queryKey: ["loans", id], queryFn: () => getLoan(id) });
}

/** Varios préstamos a la vez (el widget Mis préstamos del Inicio). */
export function useLoans(ids: number[]) {
  return useQueries({
    queries: ids.map((id) => ({ queryKey: ["loans", id], queryFn: () => getLoan(id) })),
    combine: (rs) => ({ data: rs.flatMap((r) => (r.data ? [r.data] : [])), isPending: rs.some((r) => r.isPending) }),
  });
}

export function useCreateLoan() {
  const changed = useRecurringChanged();
  return useMutation({
    mutationFn: async (body: LoanIn) => {
      const { data, error, response } = await api.POST("/loans", { body });
      if (!data) fail(response, error);
      return data.id;
    },
    onSuccess: () => changed(),
  });
}

export function usePayLoan(id: number) {
  const changed = useRecurringChanged();
  return useMutation({
    mutationFn: async (body: PayIn) => {
      const { data, error, response } = await api.POST("/loans/{account_id}/pay", { params: { path: { account_id: id } }, body });
      if (!data) fail(response, error);
      return data.id;
    },
    onSuccess: () => changed(),
  });
}

// --- Pendientes ----------------------------------------------------------------------------------

export type Inbox = components["schemas"]["InboxOut"];
export type Notice = components["schemas"]["NoticeOut"];
export type Activity = components["schemas"]["ActivityOut"];
/** De qué cuelga un recordatorio: un movimiento, una persona, una cuenta o nada. */
export type ActivityTarget = { move_id?: number; partner_id?: number; account_id?: number };

const PENDING = ["pending"] as const;
const ACTIVITIES = ["activities"] as const;

/** La bandeja: los avisos que calcula PPM, tus recordatorios y lo pospuesto. */
export function usePending() {
  return useQuery({
    queryKey: PENDING,
    queryFn: async () => {
      const { data, error, response } = await api.GET("/pending");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Los recordatorios de un movimiento, una persona o una cuenta: los pendientes y los hechos. */
export function useActivities(target: ActivityTarget) {
  return useQuery({
    queryKey: [...ACTIVITIES, target],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/activities", { params: { query: target } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

function usePendingChanged() {
  const qc = useQueryClient();
  return () => Promise.all([qc.invalidateQueries({ queryKey: PENDING }), qc.invalidateQueries({ queryKey: ACTIVITIES })]);
}

/** Posponer un aviso hasta una fecha (`until`), o traerlo de vuelta ya (`until: null`). */
export function useSnooze() {
  const changed = usePendingChanged();
  return useMutation({
    mutationFn: async ({ key, until }: { key: string; until: string | null }) => {
      const { error, response } = until
        ? await api.POST("/pending/snooze", { body: { key, until } })
        : await api.DELETE("/pending/snooze", { params: { query: { key } } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

/** Escribir un recordatorio (sin `id`) o cambiarle el texto y la fecha. */
export function useSaveActivity() {
  const changed = usePendingChanged();
  return useMutation({
    mutationFn: async ({ id, date, summary, target }: { id?: number; date: string; summary: string; target?: ActivityTarget }) => {
      const { error, response } = id
        ? await api.PUT("/activities/{activity_id}", { params: { path: { activity_id: id } }, body: { date, summary } })
        : await api.POST("/activities", { body: { date, summary, ...target } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

export function useActivityDone() {
  const changed = usePendingChanged();
  return useMutation({
    mutationFn: async ({ id, done }: { id: number; done: boolean }) => {
      const { error, response } = await api.POST("/activities/{activity_id}/done", {
        params: { path: { activity_id: id } }, body: { done },
      });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

export function useDeleteActivity() {
  const changed = usePendingChanged();
  return useMutation({
    mutationFn: async (id: number) => {
      const { error, response } = await api.DELETE("/activities/{activity_id}", { params: { path: { activity_id: id } } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => changed(),
  });
}

// --- Adjuntos ------------------------------------------------------------------------------------

export type Attachment = components["schemas"]["AttachmentOut"];

/** Para mostrar el adjunto (inline) o descargarlo. */
/** La miniatura WebP del servidor (la foto o la primera página del PDF): liviana y guardada en el navegador. */
export function attachmentThumb(id: number) {
  return `${window.location.origin}/api/attachments/${id}/thumb`;
}

/** Lo que muestra el visor: la foto, o una página del PDF como imagen. */
export function attachmentView(id: number, page = 1) {
  return `${window.location.origin}/api/attachments/${id}/view${page > 1 ? `?page=${page}` : ""}`;
}

export function attachmentUrl(id: number, download = false) {
  return `${window.location.origin}/api/attachments/${id}/file${download ? "?download=true" : ""}`;
}

export function useAttachments(moveId: number) {
  return useQuery({
    queryKey: [...MOVES, moveId, "attachments"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/moves/{move_id}/attachments", { params: { path: { move_id: moveId } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Adjuntar una foto o un PDF a un movimiento (el id va al llamar: en Registrar se conoce al guardar). */
export function useUploadAttachment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ moveId, file }: { moveId: number; file: File }) => {
      const form = new FormData();
      form.append("file", file, file.name);
      const { data, error, response } = await api.POST("/moves/{move_id}/attachments", {
        params: { path: { move_id: moveId } },
        body: form as never,
        bodySerializer: (b) => b as unknown as FormData,
      });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: (_d, { moveId }) => qc.invalidateQueries({ queryKey: [...MOVES, moveId, "attachments"] }),
  });
}

export function useDeleteAttachment(moveId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => {
      const { error, response } = await api.DELETE("/attachments/{attachment_id}", { params: { path: { attachment_id: id } } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [...MOVES, moveId, "attachments"] }),
  });
}

// --- Reportes ------------------------------------------------------------------------------------

export type ReportSummary = components["schemas"]["SummaryOut"];
export type CategoryReport = components["schemas"]["CategoryReportOut"];
export type FlowReport = components["schemas"]["FlowReportOut"];
export type NetWorthReport = components["schemas"]["NetWorthReportOut"];
export type PeopleReport = components["schemas"]["PeopleReportOut"];

/** Los reportes se recalculan cuando cambia un movimiento (comparten la llave de Movimientos). */
const REPORTS = [...MOVES, "reports"] as const;

export function useReportSummary(month: string) {
  return useQuery({
    queryKey: [...REPORTS, "summary", month],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/reports/summary", { params: { query: { month } } });
      if (!data) fail(response, error);
      return data;
    },
    placeholderData: (previous) => previous,
  });
}

export function useCategoryReport(kind: "expense" | "income", period: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...REPORTS, kind, period],
    queryFn: async () => {
      const { data, error, response } = kind === "expense"
        ? await api.GET("/reports/expenses", { params: { query: { period } } })
        : await api.GET("/reports/income", { params: { query: { period } } });
      if (!data) fail(response, error);
      return data;
    },
    placeholderData: (previous) => previous,
  });
}

export function useFlowReport(period: string) {
  return useQuery({
    queryKey: [...REPORTS, "flow", period],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/reports/flow", { params: { query: { period } } });
      if (!data) fail(response, error);
      return data;
    },
    placeholderData: (previous) => previous,
  });
}

export type CashLine = FlowReport["cash"]["lines"][number];
export type CashMove = components["schemas"]["CashMoveOut"];

/** Los movimientos de una línea de «Tu plata» (en un año, mes por mes); se piden al abrir su hoja. */
export function useFlowMoves(period: string, line: Pick<CashLine, "kind" | "direction"> | null) {
  return useQuery({
    queryKey: [...REPORTS, "flow", period, "moves", line?.kind, line?.direction],
    enabled: line !== null && line.kind !== "fx",
    queryFn: async () => {
      const { data, error, response } = await api.GET("/reports/flow/moves", {
        params: { query: { period, kind: line!.kind, direction: line!.direction } },
      });
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useNetWorthReport(enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...REPORTS, "net-worth"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/reports/net-worth");
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function usePeopleReport(enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...REPORTS, "people"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/reports/people");
      if (!data) fail(response, error);
      return data;
    },
  });
}

// --- X4 · Cierre de periodo ----------------------------------------------------------------------

export type Closing = components["schemas"]["ClosingOut"];

/** El cierre y qué impide cerrar hasta una fecha (sin fecha: el fin del mes pasado). */
export function useClosing(date?: string) {
  return useQuery({
    queryKey: ["closing", date ?? "suggested"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/closing", { params: { query: date ? { date } : {} } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Cerrar hasta una fecha, moverla (atrás reabre) o reabrir todo (null). */
export function useSetLock() {
  const qc = useQueryClient();
  const changed = useMovesChanged();
  return useMutation({
    mutationFn: async (lock_date: string | null) => {
      const { data, error, response } = await api.PUT("/closing", { body: { lock_date } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: ["closing"] }), qc.invalidateQueries({ queryKey: ["me"] }), changed()]),
  });
}

// --- Etiquetas ----------------------------------------------------------------------------------

export type Tag = components["schemas"]["TagOut"];
export type TagRef = components["schemas"]["TagRefOut"];
export type TagReport = components["schemas"]["TagReportOut"];
type TagPatch = components["schemas"]["TagPatch"];

const TAGS = ["tags"] as const;

export function useTags(enabled = true) {
  return useQuery({
    enabled,
    queryKey: TAGS,
    queryFn: async () => {
      const { data, error, response } = await api.GET("/tags");
      if (!data) fail(response, error);
      return data;
    },
  });
}

export function useCreateTag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (name: string) => {
      const { data, error, response } = await api.POST("/tags", { body: { name } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: TAGS }),
  });
}

/** Renombrar, color o archivar: también cambia cómo se ven los movimientos que la llevan. */
export function useUpdateTag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, ...body }: TagPatch & { id: number }) => {
      const { error, response } = await api.PATCH("/tags/{tag_id}", { params: { path: { tag_id: id } }, body });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: TAGS }), qc.invalidateQueries({ queryKey: MOVES })]),
  });
}

export function useDeleteTag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => {
      const { error, response } = await api.DELETE("/tags/{tag_id}", { params: { path: { tag_id: id } } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: TAGS }), qc.invalidateQueries({ queryKey: MOVES })]),
  });
}

export function useSetMoveTags(moveId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (tag_ids: number[]) => {
      const { error, response } = await api.PUT("/moves/{move_id}/tags", { params: { path: { move_id: moveId } }, body: { tag_ids } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: TAGS }), qc.invalidateQueries({ queryKey: MOVES })]),
  });
}

export function useTagReport(period: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...REPORTS, "tags", period],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/reports/tags", { params: { query: { period } } });
      if (!data) fail(response, error);
      return data;
    },
    placeholderData: (previous) => previous,
  });
}

/** «Con quién» de un gasto o un ingreso: solo informativo. */
export function useSetWithPartner(moveId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (partner_id: number | null) => {
      const { data, error, response } = await api.PUT("/moves/{move_id}/with-partner", { params: { path: { move_id: moveId } }, body: { partner_id } });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: MOVES }),
  });
}

// --- Presupuesto: un tope y su reparto ---------------------------------------------------------

export type BudgetMonth = components["schemas"]["BudgetMonthOut"];
export type BudgetGroup = components["schemas"]["BudgetGroupOut"];
export type BudgetCategory = components["schemas"]["BudgetCategoryOut"];
export type BudgetLine = components["schemas"]["BudgetLineOut"];
export type PlanIn = components["schemas"]["PlanIn"];

/** Bajo «home»: todo lo que cambia el Inicio (un movimiento, una categoría) también vuelve a pedir el
 *  presupuesto, sin repetir la lista de qué invalida a qué. */
const BUDGET = ["home", "budget"] as const;

export function useBudget(month?: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...BUDGET, "month", month ?? "hoy"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/budget", { params: { query: month ? { month } : {} } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Los movimientos del mes que cuentan en una línea (un grupo o una categoría). */
export function useBudgetLines(accountId: number, month: string) {
  return useQuery({
    queryKey: [...BUDGET, "lines", accountId, month],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/budget/lines/{account_id}",
        { params: { path: { account_id: accountId }, query: { month } } });
      if (!data) fail(response, error);
      return data;
    },
  });
}

function useBudgetChanged() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: BUDGET });
}

/** Guardar el plan desde un mes: vale ese mes y los que siguen, hasta que lo cambies. */
export function useSaveBudget() {
  const changed = useBudgetChanged();
  return useMutation({
    mutationFn: async (body: PlanIn) => {
      const { data, error, response } = await api.PUT("/budget", { body });
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => changed(),
  });
}

/** Borrar el presupuesto: todos los planes. Los movimientos no cambian. */
export function useResetBudget() {
  const changed = useBudgetChanged();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.DELETE("/budget");
      if (!data) fail(response, error);
      return data;
    },
    onSuccess: () => changed(),
  });
}

// --- Apps conectadas: Claude en PPM (boceto Caso35) ----------------------------------------------

export type ConnectedApp = components["schemas"]["ConnectedAppOut"];
export type AuthorizeIn = components["schemas"]["AuthorizeIn"];

const APPS = ["apps"] as const;

/** Mi cuenta › Apps conectadas: la dirección para pegar en Claude y las apps con su tarjeta. */
export function useApps() {
  return useQuery({
    queryKey: APPS,
    queryFn: async () => {
      const { data, error, response } = await api.GET("/me/apps");
      if (!data) fail(response, error);
      return data;
    },
  });
}

/** Desconectar: la app ya no ve ni anota. Lo que anotó se queda. */
export function useDisconnectApp() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => {
      const { error, response } = await api.DELETE("/me/apps/{grant_id}", { params: { path: { grant_id: id } } });
      if (!response.ok) fail(response, error);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: APPS }),
  });
}

/** La pregunta «¿Dejas que … entre a tu PPM?»: quién pide, desde dónde y como quién entras. */
export function useAuthorizeRequest(body: AuthorizeIn | null) {
  return useQuery({
    enabled: body !== null,
    queryKey: ["authorize", body],
    queryFn: async () => {
      const { data, error, response } = await api.POST("/oauth/request", { body: body! });
      if (!data) fail(response, error);
      return data;
    },
    retry: false,
    staleTime: Infinity,
  });
}

/** Permitir o no: devuelve adónde va el navegador (de vuelta a la app). */
export function useAuthorizeDecision() {
  return useMutation({
    mutationFn: async (body: AuthorizeIn & { allow: boolean }) => {
      const { data, error, response } = await api.POST("/oauth/decision", { body });
      if (!data) fail(response, error);
      return data.redirect;
    },
  });
}
