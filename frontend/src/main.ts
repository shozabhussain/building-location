import './style.css';
import { locate, RequestError, type LocationResult, type Point3D } from './api';

// Find the form controls in index.html. The generic type tells TypeScript
// which kind of HTML element each ID is expected to refer to.
const element = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const form = element<HTMLFormElement>('location-form');
const submit = element<HTMLButtonElement>('submit');
const example = element<HTMLButtonElement>('example');
const result = element('result');
const panel = element('result-panel');
const errorBox = element('request-error');
const errorMessage = element('error-message');
const queriedPoint = element('queried-point');
const announcement = element('form-announcement');
const axes = ['x', 'y', 'z'] as const;
// Build an object like { x: inputForX, y: inputForY, z: inputForZ } so each
// coordinate field can be found by its axis name.
const inputs = Object.fromEntries(
  axes.map(axis => [axis, element<HTMLInputElement>(axis)]),
) as Record<typeof axes[number], HTMLInputElement>;

// Each change to the form advances this counter. It lets the UI ignore results
// from requests that are no longer current; the controller can also cancel work.
let sequence = 0;
let active: AbortController | undefined;

function setText(tag: string, text: string, className?: string): HTMLElement {
  // Use textContent so names and messages are displayed as text, not treated
  // as HTML markup by the browser.
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) {
    node.className = className;
  }
  return node;
}

function cancelPending() {
  // Invalidate any in-flight request before aborting it, since an abort may
  // arrive after the request has already completed.
  sequence += 1;
  active?.abort();
  active = undefined;
  // Restore the controls in case a search was showing its loading state.
  panel.removeAttribute('aria-busy');
  submit.replaceChildren(document.createTextNode('Find location '), setText('span', '↗'));
}

function clearErrors() {
  // Remove old request/field errors before showing feedback for a new attempt.
  errorBox.hidden = true;
  announcement.textContent = '';
  for (const axis of axes) {
    inputs[axis].removeAttribute('aria-invalid');
    element(`${axis}-error`).textContent = '';
  }
}

function fieldError(axis: typeof axes[number], message: string) {
  // Mark the field for both visual styling and assistive technology, and put
  // its explanation beside that field.
  inputs[axis].setAttribute('aria-invalid', 'true');
  element(`${axis}-error`).textContent = message;
}

function showResult(value: LocationResult) {
  // Replace the previous message with text appropriate to the API outcome.
  result.replaceChildren();
  result.dataset.state = value.outcome === 'FLOOR_FOUND' ? 'found' : 'neutral';
  const label = value.outcome === 'FLOOR_FOUND'
    ? 'LOCATION FOUND'
    : value.outcome === 'BUILDING_FOUND'
      ? 'BUILDING FOUND'
      : 'NO BUILDING FOUND';

  result.append(setText('p', label, 'result-label'));

  if (value.outcome === 'FLOOR_FOUND') {
    result.append(setText('h3', value.building), setText('p', value.floor, 'floor-name'));
  } else if (value.outcome === 'BUILDING_FOUND') {
    result.append(setText('h3', value.building), setText('p', 'No floor was found at this location.'));
  } else if (value.reason === 'EMPTY_DATASET') {
    result.append(
      setText('h3', 'No buildings available'),
      setText('p', 'No buildings are available in the loaded dataset.'),
    );
  } else {
    result.append(
      setText(
        'h3',
        value.reason === 'OUTSIDE_BUILDINGS' ? 'Outside the buildings' : 'No building found',
      ),
      setText('p', value.reason === 'OUTSIDE_BUILDINGS'
        ? 'The point is outside all buildings in the loaded dataset.'
        : 'No building was found at this location.'),
    );
  }
}

function edited() {
  // A displayed result belongs to the old coordinates, so cancel its request
  // and reset the screen whenever the user edits any coordinate.
  cancelPending();
  clearErrors();
  queriedPoint.hidden = true;
  result.dataset.state = 'idle';
  result.replaceChildren(
    setText('h3', 'Ready for a new point'),
    setText('p', 'Select Find location to check these coordinates.'),
  );
}

// Keep the screen in sync as the user types, before they submit again.
for (const input of Object.values(inputs)) {
  input.addEventListener('input', edited);
}

// Fill in a known sample point to make the form easy to try.
example.addEventListener('click', () => {
  for (const axis of axes) {
    inputs[axis].value = '11';
  }
  edited();
  inputs.x.focus();
});

// The retry button submits the same form, so it uses the same validation path.
element('retry').addEventListener('click', () => form.requestSubmit());

form.addEventListener('submit', async event => {
  // Handle the request in this file instead of letting the browser navigate.
  event.preventDefault();
  cancelPending();
  clearErrors();
  queriedPoint.hidden = true;

  const point = {} as Point3D;
  let invalid = false;

  // Read and validate all three values before sending anything to the API.
  for (const axis of axes) {
    const input = inputs[axis];
    const value = input.valueAsNumber;

    if (input.value.trim() === '' || !Number.isFinite(value) || input.validity.badInput) {
      fieldError(axis, 'Enter a finite number.');
      invalid = true;
    } else {
      point[axis] = value;
    }
  }

  if (invalid) {
    // Show field-level feedback and move keyboard focus to the first problem.
    result.replaceChildren(
      setText('h3', 'Check your coordinates'),
      setText('p', 'Enter a number for each axis to continue.'),
    );
    result.dataset.state = 'idle';
    announcement.textContent = 'Check the highlighted coordinate fields.';
    axes.map(axis => inputs[axis]).find(input => input.hasAttribute('aria-invalid'))?.focus();
    return;
  }

  // Save this request's sequence number. If the user edits or submits again,
  // this request must not overwrite the newer screen state when it finishes.
  const current = sequence;
  active = new AbortController();
  // Give immediate feedback while the browser waits for the API response.
  result.dataset.state = 'loading';
  result.replaceChildren(
    setText('h3', 'Finding your location…'),
    setText('p', 'Checking the building data.'),
  );
  panel.setAttribute('aria-busy', 'true');
  submit.textContent = 'Searching…';

  try {
    // Send the point and an abort signal; only the latest request may update UI.
    const value = await locate(point, active.signal);
    if (current !== sequence) {
      return;
    }

    // Keep the submitted coordinates visible alongside the API result.
    showResult(value);
    queriedPoint.textContent = `QUERIED POINT · (${point.x}, ${point.y}, ${point.z}) m`;
    queriedPoint.hidden = false;
  } catch (error) {
    if (current !== sequence) {
      return;
    }

    // Keep network/API failures separate from a valid "no building" result.
    result.dataset.state = 'error';
    result.replaceChildren(
      setText('h3', 'Location unavailable'),
      setText('p', 'Your coordinates have been kept. You can try again.'),
    );
    errorMessage.textContent = error instanceof Error
      ? error.message
      : 'The request failed. Please try again.';
    errorBox.hidden = false;
    if (error instanceof RequestError) {
      for (const axis of error.fields) {
        fieldError(axis as typeof axes[number], 'Check this coordinate.');
      }
    }
  } finally {
    // An older request must not clear the loading state of a newer request.
    if (current === sequence) {
      panel.removeAttribute('aria-busy');
      submit.replaceChildren(document.createTextNode('Find location '), setText('span', '↗'));
      active = undefined;
    }
  }
});
