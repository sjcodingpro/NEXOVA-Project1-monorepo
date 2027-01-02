import RequireAuth from "@/components/RequireAuth";

export default function SupportChatLayout({ children }: { children: React.ReactNode }) {
  return <RequireAuth>{children}</RequireAuth>;
}
