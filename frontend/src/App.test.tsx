import { render } from '@testing-library/react';
import { describe, test, expect } from 'vitest';
import App from './App';

describe('App Component', () => {
  test('renders without crashing', () => {
    const { container } = render(<App />);
    expect(container).toBeDefined();
  });

  test('renders proof of concept notice with server-provided gateways', async () => {
    const { getByText, findByText } = render(<App />);
    expect(getByText(/Proof of Concept/)).toBeDefined();
    expect(
      await findByText(/Gateways: NYC · MIA · CLT · LON · PAR · AMS · FRA/),
    ).toBeDefined();
  });
});
