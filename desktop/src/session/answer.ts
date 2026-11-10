import type { PermissionChoice } from "@/contract/types";
import type { RpcClient } from "@/rpc/client";

// One answer per ask, wherever it comes from (the card, a double click, an OS notification).
const answered = new Set<string>();

export async function answerAsk(c: RpcClient, sessionId: string, askId: string, choice: PermissionChoice): Promise<void> {
  const key = `${sessionId}/${askId}`;
  if (answered.has(key)) return;
  answered.add(key);
  try {
    await c.call("permission.answer", { sessionId, askId, choice });
  } catch (e) {
    answered.delete(key); // not delivered: the person may answer again
    throw e;
  }
}

export function resetAnswers() { answered.clear(); }
