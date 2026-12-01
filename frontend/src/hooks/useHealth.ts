import { useQuery } from "@tanstack/react-query";
import { api } from "@/services/api";

export const useHealth = () =>
  useQuery({ queryKey: ["health"], queryFn: api.health, retry: false, refetchInterval: 30_000 });
