import { Fragment } from "react";

/**
 * Placeholders shaped like the campaign screen, shown only while its data loads. Purely visual:
 * they are hidden from screen readers, which hear the loading message instead.
 */

const DETAIL_WIDTHS = ["60%", "35%", "20%", "45%", "30%"];

function Bar({ width, className = "" }: { width: string; className?: string }) {
  return <span className={`skeleton skeleton-line ${className}`} style={{ width }} />;
}

/** Label / value rows, like the `details` lists on the campaign cards. */
export function DetailsSkeleton({ rows }: { rows: number }) {
  return (
    <dl className="details" aria-hidden="true">
      {Array.from({ length: rows }, (_, index) => (
        <Fragment key={index}>
          <dt>
            <Bar width="8rem" />
          </dt>
          <dd>
            <Bar width={DETAIL_WIDTHS[index % DETAIL_WIDTHS.length] ?? "40%"} />
          </dd>
        </Fragment>
      ))}
    </dl>
  );
}

/** The member list: tabs, then rows with avatar, name, contact and status placeholders. */
function MembersSkeleton({ rows }: { rows: number }) {
  return (
    <section aria-hidden="true">
      <Bar width="6rem" className="skeleton-heading" />
      <div className="skeleton-tabs">
        <span className="skeleton skeleton-pill" />
        <span className="skeleton skeleton-pill" />
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">
                <Bar width="4rem" />
              </th>
              <th scope="col">
                <Bar width="6rem" />
              </th>
              <th scope="col">
                <Bar width="5rem" />
              </th>
              <th scope="col">
                <Bar width="5rem" />
              </th>
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: rows }, (_, index) => (
              <tr key={index}>
                <td>
                  <div className="skeleton-person">
                    <span className="skeleton skeleton-avatar" />
                    <div className="skeleton-person-text">
                      <Bar width="9rem" />
                      <Bar width="6rem" />
                    </div>
                  </div>
                </td>
                <td>
                  <Bar width="7rem" />
                </td>
                <td>
                  <span className="skeleton skeleton-pill" />
                </td>
                <td>
                  <span className="skeleton skeleton-pill" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** The whole campaign screen while the campaign and its members load. */
export function CampaignPageSkeleton() {
  return (
    <div role="status">
      <span className="sr-only">Loading campaign…</span>
      <div aria-hidden="true">
        <div className="page-header">
          <div>
            <Bar width="16rem" className="skeleton-title" />
            <Bar width="11rem" />
          </div>
          <span className="skeleton skeleton-pill" />
        </div>
        {/* Campaign details: care gaps, calling window, calls per patient, who created / approved. */}
        <section className="card">
          <DetailsSkeleton rows={5} />
        </section>
        {/* Schedule availability: time duration, patients and call slots. */}
        <section className="card">
          <Bar width="12rem" className="skeleton-heading" />
          <DetailsSkeleton rows={5} />
        </section>
        <section className="card">
          <Bar width="5rem" className="skeleton-heading" />
          <div className="row-actions">
            <span className="skeleton skeleton-button" />
            <span className="skeleton skeleton-button" />
            <span className="skeleton skeleton-button" />
          </div>
        </section>
        <MembersSkeleton rows={6} />
      </div>
    </div>
  );
}
