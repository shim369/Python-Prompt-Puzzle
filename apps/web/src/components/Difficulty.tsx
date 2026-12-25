export function Difficulty({ level, label }: { level: number; label: string }) {
  return (
    <span className="inline-flex items-center gap-0.5" aria-label={`${label}: ${level} / 3`}>
      {[1, 2, 3].map((step) => (
        <span
          key={step}
          aria-hidden="true"
          className={`h-2 w-4 rounded-full ${
            step <= level ? "bg-amber-500" : "bg-stone-300 dark:bg-stone-700"
          }`}
        />
      ))}
    </span>
  );
}
