import ReportDashboard from "@/components/report-dashboard";

export default async function RepositoryPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ReportDashboard repoId={id} />;
}
