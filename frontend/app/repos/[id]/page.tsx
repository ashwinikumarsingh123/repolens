import ReportDashboard from "@/components/report-dashboard";

export default function RepositoryPage({ params }: { params: { id: string } }) {
  return <ReportDashboard repoId={params.id} />;
}
