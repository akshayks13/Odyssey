export default function PrivacyPage() {
  return (
    <article className="mx-auto max-w-2xl space-y-4 px-4 py-12 text-muted sm:px-6">
      <h1 className="font-display text-3xl font-semibold text-ink">Trip data and privacy</h1>
      <p>Odyssey links trips to this browser with a private cookie. Keep that cookie to reopen your trips on this device. Your saved alternative places are stored in this browser. You can export or delete trips from Manage trip.</p>
      <p>Planning and chat use configured model providers such as Gemini. They receive the trip description, any edits, and the trip details needed for the request. Place lookups and weather requests also go to mapping and weather providers. Leave personal identifiers and contact details out of your trip descriptions.</p>
      <p>A view-only link shares the published itinerary, including its dates and route, with anyone who has the link. It expires after seven days. You can revoke it from Manage trip. A viewer can make an independent copy of the itinerary.</p>
    </article>
  );
}
