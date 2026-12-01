import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="p-10 text-center">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <Link to="/" className="mt-2 inline-block text-sm underline">Go to dashboard</Link>
    </div>
  );
}
