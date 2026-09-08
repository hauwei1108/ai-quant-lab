export type Tab =
  | "overview"
  | "performance"
  | "trades"
  | "strategies"
  | "operations";

export type AsyncState<T> = {
  data: T | null;
  loading: boolean;
  error: string | null;
  fetchedAt: number | null;
};
