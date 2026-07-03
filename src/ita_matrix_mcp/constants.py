"""Constants discovered from the ITA Matrix web app."""

API_KEY = "AIzaSyBH1mte6BdKzvf0c2mYprkyvfHCRWmfX7g"
API_BASE_URL = "https://alkalimatrix-pa.googleapis.com"
CONTENT_API_BASE_URL = "https://content-alkalimatrix-pa.googleapis.com"

APPLICATION_KEY = "applications/matrix"
AUTH_APPS_NAMESPACE = "alkali_v2"
AUTH_ENTITIES_NAMESPACE = "alkali_v2"

DEFAULT_HEADERS = {
    "x-alkali-application-key": APPLICATION_KEY,
    "x-alkali-auth-apps-namespace": AUTH_APPS_NAMESPACE,
    "x-alkali-auth-entities-namespace": AUTH_ENTITIES_NAMESPACE,
    "X-JavaScript-User-Agent": "google-api-javascript-client/1.1.0",
    "X-Requested-With": "XMLHttpRequest",
    "X-Goog-Encode-Response-If-Executable": "base64",
    "Referer": "https://matrix.itasoftware.com/",
    "Origin": "https://matrix.itasoftware.com",
}

SUMMARIZER_SETS = {
    "wholeTrip": [
        "carrierStopMatrix",
        "currencyNotice",
        "solutionList",
        "itineraryPriceSlider",
        "itineraryCarrierList",
        "itineraryDepartureTimeRanges",
        "itineraryArrivalTimeRanges",
        "durationSliderItinerary",
        "itineraryOrigins",
        "itineraryDestinations",
        "itineraryStopCountList",
        "warningsItinerary",
    ],
    "bySlice": [
        "sliceSelections",
        "carrierStopMatrixSlice",
        "solutionListSlice",
        "priceSliderSlice",
        "carrierListSlice",
        "departureTimeRangesSlice",
        "arrivalTimeRangesSlice",
        "durationSliderSlice",
        "originsSlice",
        "destinationsSlice",
        "stopCountListSlice",
        "warningsSlice",
        "currencyNotice",
    ],
    "bySliceComplete": ["sliceSelectionsComplete"],
    "timebar": [
        "timeline",
        "timelineCarriers",
        "sliceSelections",
        "carrierStopMatrixSlice",
        "priceSliderSlice",
        "carrierListSlice",
        "departureTimeRangesSlice",
        "arrivalTimeRangesSlice",
        "durationSliderSlice",
        "originsSlice",
        "destinationsSlice",
        "originCodesSlice",
        "destinationCodesSlice",
        "stopCountListSlice",
        "warningsSlice",
        "currencyNotice",
    ],
    "timebarsOneWay": [
        "timeline",
        "timelineCarriers",
        "carrierStopMatrix",
        "priceSliderSlice",
        "carrierListSlice",
        "departureTimeRangesSlice",
        "arrivalTimeRangesSlice",
        "durationSliderSlice",
        "originsSlice",
        "destinationsSlice",
        "originCodesSlice",
        "destinationCodesSlice",
        "stopCountListSlice",
        "warningsSlice",
        "currencyNotice",
    ],
    "calendarOneWay": [
        "calendarOneWay",
        "overnightFlightsCalendar",
        "itineraryStopCountList",
        "itineraryCarrierList",
        "currencyNotice",
    ],
    "calendarRoundTrip": [
        "calendar",
        "overnightFlightsCalendar",
        "itineraryStopCountList",
        "itineraryCarrierList",
        "currencyNotice",
    ],
    "viewDetails": ["bookingDetails"],
    "viewRules": ["fareRules"],
}

DEFAULT_PAX = {
    "adults": 1,
    "children": 0,
    "infantsInLap": 0,
    "infantsInSeat": 0,
    "seniors": 0,
    "youth": 0,
}

CABIN_CLASSES = ["COACH", "PREMIUM-COACH", "BUSINESS", "FIRST"]

CABIN_DISPLAY_NAMES = {
    "COACH": "Cheapest available",
    "PREMIUM-COACH": "Premium Economy",
    "BUSINESS": "Business class or higher",
    "FIRST": "First class",
}

STOP_LIMIT_OPTIONS = {
    -1: "No limit",
    0: "Nonstop only",
    1: "Up to 1 stop",
    2: "Up to 2 stops",
}

EXTRA_STOP_OPTIONS = {
    -1: "No limit",
    0: "No extra stops",
    1: "Up to 1 extra stop",
    2: "Up to 2 extra stops",
}
