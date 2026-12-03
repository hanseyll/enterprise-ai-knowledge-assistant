import { Link, useLocation } from "react-router-dom";

export function NotFound() {
  const { pathname } = useLocation();
  return (
    <div className="content">
      <div className="page">
        <div className="not-found">
          <h1>Page not found</h1>
          <p>
            There is no page at <span className="mono">{pathname}</span>. The assistant, documents, search lab and usage
            pages are in the menu.
          </p>
          <Link className="btn btn-primary" to="/" style={{ textDecoration: "none" }}>
            Go to Ask
          </Link>
        </div>
      </div>
    </div>
  );
}
