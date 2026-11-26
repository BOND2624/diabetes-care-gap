import { Link } from "react-router-dom";
import { PageHeader } from "./PageHeader";

export function ForbiddenPage() {
  return (
    <>
      <PageHeader title="Not authorized" description="Your role does not have access to this page." />
      <Link to="/dashboard">Go to the dashboard</Link>
    </>
  );
}
