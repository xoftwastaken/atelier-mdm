import { redirect } from "next/navigation";
import MessageInbox from "@/components/MessageInbox";
import PublicHeader from "@/components/PublicHeader";

export default async function Page({ searchParams }: {
  searchParams: Promise<{ org?: string | string[]; to?: string | string[] }>;
}) {
  const { org, to } = await searchParams;
  if (typeof org === "string" && org) {
    redirect("/workspace?" + new URLSearchParams({ org, tab: "messages" }));
  }
  const target = typeof to === "string" ? to : "";
  return <>
    <PublicHeader />
    <main className="feed-main messages-page" id="main-content">
      <header className="feed-heading">
        <h1>Сообщения</h1>
        <p>Ваши личные диалоги с модными домами.</p>
      </header>
      <MessageInbox key={target} scope={{ kind: "personal", target }} />
    </main>
  </>;
}
