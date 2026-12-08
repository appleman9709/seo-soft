"use client";
export default function ErrorPage({ reset }: { reset: () => void }) { return <main><h1>Ошибка / Error</h1><p role="alert">Не удалось загрузить проект / Could not load project.</p><button type="button" onClick={reset}>Повторить / Retry</button></main>; }
