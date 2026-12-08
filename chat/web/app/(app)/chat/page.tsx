import { StockChat } from "@/components/StockChat";
import { getBootstrap } from "@/lib/backend";

export default async function ChatPage() {
  // Suggested questions use the first holdings; the chat still works if the API is down.
  const held = await getBootstrap()
    .then((d) => d.holdings.map((h) => h.symbol))
    .catch(() => []);
  return <StockChat heldSymbols={held} />;
}
