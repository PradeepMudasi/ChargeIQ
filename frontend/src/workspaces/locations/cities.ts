// Selected places from the U.S. Census Gazetteer, normalized to city and USPS state.
// https://www.census.gov/geographies/reference-files/2024/geo/gazetter-file.html
export const cities = [
  'Anchorage, AK', 'Birmingham, AL', 'Huntsville, AL', 'Little Rock, AR', 'Phoenix, AZ', 'Scottsdale, AZ', 'Tucson, AZ',
  'Anaheim, CA', 'Berkeley, CA', 'Cupertino, CA', 'Fremont, CA', 'Fresno, CA', 'Long Beach, CA', 'Los Angeles, CA',
  'Monterey, CA', 'Oakland, CA', 'Palo Alto, CA', 'Redwood City, CA', 'Sacramento, CA', 'San Diego, CA',
  'San Francisco, CA', 'San Jose, CA', 'San Mateo, CA', 'Santa Barbara, CA', 'Santa Clara, CA', 'Santa Cruz, CA', 'Sunnyvale, CA',
  'Colorado Springs, CO', 'Denver, CO', 'Hartford, CT', 'Washington, DC', 'Wilmington, DE', 'Jacksonville, FL', 'Miami, FL',
  'Orlando, FL', 'Tampa, FL', 'Atlanta, GA', 'Savannah, GA', 'Honolulu, HI', 'Des Moines, IA', 'Boise, ID', 'Chicago, IL',
  'Indianapolis, IN', 'Wichita, KS', 'Louisville, KY', 'Baton Rouge, LA', 'New Orleans, LA', 'Boston, MA', 'Cambridge, MA',
  'Baltimore, MD', 'Portland, ME', 'Ann Arbor, MI', 'Detroit, MI', 'Minneapolis, MN', 'Saint Paul, MN', 'Kansas City, MO',
  'St. Louis, MO', 'Jackson, MS', 'Billings, MT', 'Charlotte, NC', 'Raleigh, NC', 'Fargo, ND', 'Lincoln, NE', 'Omaha, NE',
  'Manchester, NH', 'Jersey City, NJ', 'Newark, NJ', 'Albuquerque, NM', 'Santa Fe, NM', 'Las Vegas, NV', 'Reno, NV',
  'Albany, NY', 'Buffalo, NY', 'New York, NY', 'Cincinnati, OH', 'Cleveland, OH', 'Columbus, OH',
  'Oklahoma City, OK', 'Tulsa, OK', 'Eugene, OR', 'Portland, OR', 'Philadelphia, PA', 'Pittsburgh, PA', 'Providence, RI',
  'Charleston, SC', 'Columbia, SC', 'Sioux Falls, SD', 'Knoxville, TN', 'Memphis, TN', 'Nashville, TN',
  'Austin, TX', 'Dallas, TX', 'El Paso, TX', 'Fort Worth, TX', 'Houston, TX', 'San Antonio, TX', 'Salt Lake City, UT',
  'Richmond, VA', 'Virginia Beach, VA', 'Burlington, VT', 'Seattle, WA', 'Spokane, WA', 'Tacoma, WA',
  'Madison, WI', 'Milwaukee, WI', 'Charleston, WV', 'Cheyenne, WY',
];

export const defaultJourney = ['San Francisco, CA', 'San Jose, CA'] as const;
export const exampleJourneys = [defaultJourney, ['Los Angeles, CA', 'San Diego, CA'], ['Seattle, WA', 'Portland, OR']] as const;

const stateNames: Record<string, string> = {
  AK: 'Alaska', AL: 'Alabama', AR: 'Arkansas', AZ: 'Arizona', CA: 'California', CO: 'Colorado',
  CT: 'Connecticut', DC: 'District of Columbia', DE: 'Delaware', FL: 'Florida', GA: 'Georgia',
  HI: 'Hawaii', IA: 'Iowa', ID: 'Idaho', IL: 'Illinois', IN: 'Indiana', KS: 'Kansas', KY: 'Kentucky',
  LA: 'Louisiana', MA: 'Massachusetts', MD: 'Maryland', ME: 'Maine', MI: 'Michigan', MN: 'Minnesota',
  MO: 'Missouri', MS: 'Mississippi', MT: 'Montana', NC: 'North Carolina', ND: 'North Dakota',
  NE: 'Nebraska', NH: 'New Hampshire', NJ: 'New Jersey', NM: 'New Mexico', NV: 'Nevada',
  NY: 'New York', OH: 'Ohio', OK: 'Oklahoma', OR: 'Oregon', PA: 'Pennsylvania', RI: 'Rhode Island',
  SC: 'South Carolina', SD: 'South Dakota', TN: 'Tennessee', TX: 'Texas', UT: 'Utah', VA: 'Virginia',
  VT: 'Vermont', WA: 'Washington', WI: 'Wisconsin', WV: 'West Virginia', WY: 'Wyoming',
};

export function matchesState(code: string, state: string | null) {
  if (!state) return false;
  const value = state.trim().toLowerCase();
  return value === code.toLowerCase() || value === stateNames[code.toUpperCase()]?.toLowerCase();
}
