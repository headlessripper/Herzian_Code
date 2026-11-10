import { useConnection } from "@/rpc/BackendProvider";

export function Banner() {
  const state = useConnection();
  if (state === "open") return null;
  return <div className="banner" role="status">Alpha Code isn't running. Retrying&hellip;</div>;
}
