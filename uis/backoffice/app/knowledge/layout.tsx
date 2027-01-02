import RequireAuth from "@/components/RequireAuth";

export default function KnowledgeLayout({ children }: { children: React.ReactNode }) {
  return <RequireAuth>{children}</RequireAuth>;
}
