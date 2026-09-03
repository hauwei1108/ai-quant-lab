export type Tab =
  | "overview"
  | "session"
  | "performance"
  | "trades"
  | "strategies"
  | "operations";

export type AsyncState<T> = {
  data: T | null;
  loading: boolean;
  error: string | null;
};
