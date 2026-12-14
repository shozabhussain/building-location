export type Point3D = { x: number; y: number; z: number };
export type LocationResult =
  | { outcome: 'FLOOR_FOUND'; building: string; floor: string }
  | { outcome: 'BUILDING_FOUND'; building: string; floor: null; reason: string }
  | { outcome: 'NO_BUILDING'; building: null; floor: null; reason: string };

export class RequestError extends Error {
  constructor(message: string, public fields: string[] = []) {
    super(message);
  }
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
const name = (value: unknown): value is string =>
  typeof value === 'string' && value.trim().length > 0;

function parseResult(value: unknown): LocationResult {
  if (record(value)) {
    if (value.outcome === 'FLOOR_FOUND' && name(value.building) && name(value.floor)) {
      return value as LocationResult;
    }
    if (
      value.outcome === 'BUILDING_FOUND' &&
      name(value.building) &&
      value.floor === null &&
      typeof value.reason === 'string'
    ) {
      return value as LocationResult;
    }
    if (
      value.outcome === 'NO_BUILDING' &&
      value.building === null &&
      value.floor === null &&
      typeof value.reason === 'string'
    ) {
      return value as LocationResult;
    }
  }

  throw new RequestError('The location service returned an unexpected response. Please try again.');
}

export async function locate(point: Point3D, signal: AbortSignal): Promise<LocationResult> {
  const url = new URL('/api/v1/locations/query', window.location.origin);
  for (const axis of ['x', 'y', 'z'] as const) {
    url.searchParams.set(axis, String(point[axis]));
  }

  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal.addEventListener('abort', cancel, { once: true });
  if (signal.aborted) {
    controller.abort();
  }

  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, 10_000);

  try {
    const response = await fetch(url, {
      method: 'GET',
      signal: controller.signal,
      cache: 'no-store',
      credentials: 'omit',
      headers: { Accept: 'application/json' },
    });

    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }

    if (!response.ok) {
      const fields = record(payload) && Array.isArray(payload.detail)
        ? payload.detail
            .filter(record)
            .filter(error =>
              Array.isArray(error.loc) &&
              error.loc.length === 2 &&
              error.loc[0] === 'query',
            )
            .map(error => String((error.loc as unknown[])[1]))
            .filter(field => ['x', 'y', 'z'].includes(field))
        : [];
      const message = response.status === 422
        ? 'The service could not accept these coordinates. Check the values and try again.'
        : response.status === 503
          ? 'The location service is not ready yet. Please try again shortly.'
          : 'The location service could not complete the request. Please try again.';

      throw new RequestError(message, fields);
    }

    return parseResult(payload);
  } catch (error) {
    if (signal.aborted) {
      throw new DOMException('Superseded', 'AbortError');
    }
    if (timedOut) {
      throw new RequestError('The request timed out. Please try again.');
    }
    if (error instanceof RequestError) {
      throw error;
    }

    throw new RequestError('Cannot reach the location service. Check your connection and try again.');
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', cancel);
  }
}
