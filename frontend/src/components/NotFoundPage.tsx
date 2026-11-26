import { Link } from "react-router-dom";
import { PageHeader } from "./PageHeader";

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Page not found" description="This page does not exist." />
      <Link to="/dashboard">Go to the dashboard</Link>
    </>
  );
}
