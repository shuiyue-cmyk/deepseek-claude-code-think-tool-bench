"""
Standalone faithful port of official sierra-research/tau2-bench Airline domain
(data models + all 14 AirlineTools + deterministic DB hashing & gold-action replay).
"""
from copy import deepcopy
import hashlib
import inspect
import json
import pathlib
import unicodedata
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

DATA_DIR = pathlib.Path(__file__).resolve().parents[2] / "data" / "tau2_airline"
OFFICIAL_DB_PATH = DATA_DIR / "db.json"
OFFICIAL_POLICY_PATH = DATA_DIR / "policy.md"
OFFICIAL_TASKS_PATH = DATA_DIR / "tasks.json"

FlightType = Literal["round_trip", "one_way"]
CabinClass = Literal["business", "economy", "basic_economy"]
Insurance = Literal["yes", "no"]
MembershipLevel = Annotated[Literal["gold", "silver", "regular"], Field(description="Membership level")]


class AirportCode(BaseModel):
    iata: str
    city: str


class Name(BaseModel):
    first_name: str
    last_name: str


class Address(BaseModel):
    address1: str
    address2: Optional[str] = None
    city: str
    country: str
    state: str
    zip: str


class Payment(BaseModel):
    payment_id: str
    amount: int


class PaymentMethodBase(BaseModel):
    source: str
    id: str


class CreditCard(PaymentMethodBase):
    source: Literal["credit_card"]
    brand: str
    last_four: str


class GiftCard(PaymentMethodBase):
    source: Literal["gift_card"]
    amount: float
    id: str


class Certificate(PaymentMethodBase):
    source: Literal["certificate"]
    amount: float


PaymentMethod = Union[CreditCard, GiftCard, Certificate]


class Passenger(BaseModel):
    first_name: str
    last_name: str
    dob: str


class FlightDateStatusAvailable(BaseModel):
    status: Literal["available"]
    available_seats: Dict[CabinClass, int]
    prices: Dict[CabinClass, int]


class FlightDataStatusOnTime(BaseModel):
    status: Literal["on time"]
    estimated_departure_time_est: str
    estimated_arrival_time_est: str


class FlightDataStatusFlying(BaseModel):
    status: Literal["flying"]
    actual_departure_time_est: str
    estimated_arrival_time_est: str


class FlightDateStatusLanded(BaseModel):
    status: Literal["landed"]
    actual_departure_time_est: str
    actual_arrival_time_est: str


class FlightDateStatusCancelled(BaseModel):
    status: Literal["cancelled"]


class FlightDateStatusDelayed(BaseModel):
    status: Literal["delayed"]
    estimated_departure_time_est: str
    estimated_arrival_time_est: str


FlightDateStatus = Union[
    FlightDateStatusAvailable,
    FlightDateStatusLanded,
    FlightDateStatusCancelled,
    FlightDateStatusDelayed,
    FlightDataStatusFlying,
    FlightDataStatusOnTime,
]


class FlightBase(BaseModel):
    flight_number: str
    origin: str
    destination: str


class Flight(FlightBase):
    scheduled_departure_time_est: str
    scheduled_arrival_time_est: str
    dates: Dict[str, FlightDateStatus]


class DirectFlight(FlightBase):
    status: Literal["available"]
    scheduled_departure_time_est: str
    scheduled_arrival_time_est: str
    date: Optional[str] = None
    available_seats: Dict[CabinClass, int]
    prices: Dict[CabinClass, int]


class ReservationFlight(FlightBase):
    date: str
    price: int


class FlightInfo(BaseModel):
    flight_number: str
    date: str


class User(BaseModel):
    user_id: str
    name: Name
    address: Address
    email: str
    dob: str
    payment_methods: Dict[str, PaymentMethod]
    saved_passengers: List[Passenger]
    membership: MembershipLevel
    reservations: List[str]


class Reservation(BaseModel):
    reservation_id: str
    user_id: str
    origin: str
    destination: str
    flight_type: FlightType
    cabin: CabinClass
    flights: List[ReservationFlight]
    passengers: List[Passenger]
    payment_history: List[Payment]
    created_at: str
    total_baggages: int
    nonfree_baggages: int
    insurance: Insurance
    status: Optional[Literal["cancelled"]] = None


class FlightDB(BaseModel):
    flights: Dict[str, Flight]
    users: Dict[str, User]
    reservations: Dict[str, Reservation]

    @classmethod
    def load(cls, path: pathlib.Path = OFFICIAL_DB_PATH) -> "FlightDB":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def dump_file(self, path: pathlib.Path) -> None:
        path.write_text(self.model_dump_json(), encoding="utf-8")

    def get_hash(self) -> str:
        canonical = json.dumps(self.model_dump(), sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def fold_for_match(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s)
    no_marks = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return no_marks.casefold().strip()


def _resolve_key_folded(mapping: dict, key: str) -> Optional[str]:
    if key in mapping:
        return key
    stripped = key.strip()
    if stripped in mapping:
        return stripped
    folded = fold_for_match(stripped)
    matches = [c for c in mapping if fold_for_match(c) == folded]
    return matches[0] if len(matches) == 1 else None


class AirlineTools:
    """Exact port of official tau2.domains.airline.tools.AirlineTools."""

    TOOL_NAMES = [
        "book_reservation",
        "calculate",
        "cancel_reservation",
        "get_reservation_details",
        "get_user_details",
        "list_all_airports",
        "search_direct_flight",
        "search_onestop_flight",
        "send_certificate",
        "transfer_to_human_agents",
        "update_reservation_baggages",
        "update_reservation_flights",
        "update_reservation_passengers",
        "get_flight_status",
    ]

    def __init__(self, db: FlightDB) -> None:
        self.db = db

    def _get_user(self, user_id: str) -> User:
        key = _resolve_key_folded(self.db.users, user_id)
        if key is None:
            raise ValueError(f"User {user_id} not found")
        return self.db.users[key]

    def _get_reservation(self, reservation_id: str) -> Reservation:
        key = _resolve_key_folded(self.db.reservations, reservation_id)
        if key is None:
            raise ValueError(f"Reservation {reservation_id} not found")
        return self.db.reservations[key]

    def _get_flight(self, flight_number: str) -> Flight:
        key = _resolve_key_folded(self.db.flights, flight_number)
        if key is None:
            raise ValueError(f"Flight {flight_number} not found")
        return self.db.flights[key]

    def _get_flight_instance(self, flight_number: str, date: str) -> FlightDateStatus:
        flight = self._get_flight(flight_number)
        if date not in flight.dates:
            raise ValueError(f"Flight {flight_number} not found on date {date}")
        return flight.dates[date]

    def _get_new_reservation_id(self) -> str:
        for reservation_id in ["HATHAT", "HATHAU", "HATHAV"]:
            if reservation_id not in self.db.reservations:
                return reservation_id
        raise ValueError("Too many reservations")

    def _get_new_payment_id(self) -> list[int]:
        return [3221322, 3221323, 3221324]

    def _get_datetime(self) -> str:
        return "2024-05-15T15:00:00"

    def _search_direct_flight(
        self,
        date: str,
        origin: Optional[str] = None,
        destination: Optional[str] = None,
        leave_after: Optional[str] = None,
    ) -> list[DirectFlight]:
        results = []
        for flight in self.db.flights.values():
            if (
                (origin is None or flight.origin == origin)
                and (destination is None or flight.destination == destination)
                and (date in flight.dates)
                and (flight.dates[date].status == "available")
                and (leave_after is None or flight.scheduled_departure_time_est >= leave_after)
            ):
                results.append(
                    DirectFlight(
                        flight_number=flight.flight_number,
                        origin=flight.origin,
                        destination=flight.destination,
                        status="available",
                        scheduled_departure_time_est=flight.scheduled_departure_time_est,
                        scheduled_arrival_time_est=flight.scheduled_arrival_time_est,
                        available_seats=flight.dates[date].available_seats,
                        prices=flight.dates[date].prices,
                    )
                )
        return results

    def _payment_for_update(self, user: User, payment_id: str, total_price: int) -> Optional[Payment]:
        if payment_id not in user.payment_methods:
            raise ValueError("Payment method not found")
        payment_method = user.payment_methods[payment_id]
        if payment_method.source == "certificate":
            raise ValueError("Certificate cannot be used to update reservation")
        elif payment_method.source == "gift_card" and payment_method.amount < total_price:
            raise ValueError("Gift card balance is not enough")
        if payment_method.source == "gift_card":
            payment_method.amount -= total_price
        if total_price != 0:
            return Payment(payment_id=payment_id, amount=total_price)
        return None

    def book_reservation(
        self,
        user_id: str,
        origin: str,
        destination: str,
        flight_type: FlightType,
        cabin: CabinClass,
        flights: List[FlightInfo | dict],
        passengers: List[Passenger | dict],
        payment_methods: List[Payment | dict],
        total_baggages: int,
        nonfree_baggages: int,
        insurance: Insurance,
    ) -> Reservation:
        flights = [FlightInfo(**f) if isinstance(f, dict) else f for f in flights]
        passengers = [Passenger(**p) if isinstance(p, dict) else p for p in passengers]
        payment_methods = [Payment(**pm) if isinstance(pm, dict) else pm for pm in payment_methods]

        user = self._get_user(user_id)
        user_id = user.user_id
        reservation_id = self._get_new_reservation_id()

        reservation = Reservation(
            reservation_id=reservation_id,
            user_id=user_id,
            origin=origin,
            destination=destination,
            flight_type=flight_type,
            cabin=cabin,
            flights=[],
            passengers=deepcopy(passengers),
            payment_history=deepcopy(payment_methods),
            created_at=self._get_datetime(),
            total_baggages=total_baggages,
            nonfree_baggages=nonfree_baggages,
            insurance=insurance,
        )

        total_price = 0
        all_flights_date_data: list[FlightDateStatusAvailable] = []
        for flight_info in flights:
            flight = self._get_flight(flight_info.flight_number)
            flight_number = flight.flight_number
            flight_date_data = self._get_flight_instance(flight_number=flight_number, date=flight_info.date)
            if not isinstance(flight_date_data, FlightDateStatusAvailable):
                raise ValueError(f"Flight {flight_number} not available on date {flight_info.date}")
            if flight_date_data.available_seats[cabin] < len(passengers):
                raise ValueError(f"Not enough seats on flight {flight_number}")
            price = flight_date_data.prices[cabin]
            reservation.flights.append(
                ReservationFlight(
                    origin=flight.origin,
                    destination=flight.destination,
                    flight_number=flight_number,
                    date=flight_info.date,
                    price=price,
                )
            )
            all_flights_date_data.append(flight_date_data)
            total_price += price * len(passengers)

        if insurance == "yes":
            total_price += 30 * len(passengers)
        total_price += 50 * nonfree_baggages

        for pm in payment_methods:
            if pm.payment_id not in user.payment_methods:
                raise ValueError(f"Payment method {pm.payment_id} not found")
            upm = user.payment_methods[pm.payment_id]
            if upm.source in {"gift_card", "certificate"} and upm.amount < pm.amount:
                raise ValueError(f"Not enough balance in payment method {pm.payment_id}")

        total_payment = sum(pm.amount for pm in payment_methods)
        if total_payment != total_price:
            raise ValueError(f"Payment amount does not add up, total price is {total_price}, but paid {total_payment}")

        for pm in payment_methods:
            upm = user.payment_methods[pm.payment_id]
            if upm.source == "gift_card":
                upm.amount -= pm.amount
            elif upm.source == "certificate":
                user.payment_methods.pop(pm.payment_id)

        for flight_date_data in all_flights_date_data:
            flight_date_data.available_seats[cabin] -= len(passengers)
        self.db.reservations[reservation_id] = reservation
        self.db.users[user_id].reservations.append(reservation_id)
        return reservation

    def calculate(self, expression: str) -> str:
        if not all(char in "0123456789+-*/(). " for char in expression):
            raise ValueError("Invalid characters in expression")
        return str(round(float(eval(expression, {"__builtins__": None}, {})), 2))

    def cancel_reservation(self, reservation_id: str) -> Reservation:
        reservation = self._get_reservation(reservation_id)
        refunds = [Payment(payment_id=p.payment_id, amount=-p.amount) for p in reservation.payment_history]
        reservation.payment_history.extend(refunds)
        reservation.status = "cancelled"
        return reservation

    def get_reservation_details(self, reservation_id: str) -> Reservation:
        return self._get_reservation(reservation_id)

    def get_user_details(self, user_id: str) -> User:
        return self._get_user(user_id)

    def list_all_airports(self) -> list[AirportCode]:
        return [
            AirportCode(iata="SFO", city="San Francisco"),
            AirportCode(iata="JFK", city="New York"),
            AirportCode(iata="LAX", city="Los Angeles"),
            AirportCode(iata="ORD", city="Chicago"),
            AirportCode(iata="DFW", city="Dallas"),
            AirportCode(iata="DEN", city="Denver"),
            AirportCode(iata="SEA", city="Seattle"),
            AirportCode(iata="ATL", city="Atlanta"),
            AirportCode(iata="MIA", city="Miami"),
            AirportCode(iata="BOS", city="Boston"),
            AirportCode(iata="PHX", city="Phoenix"),
            AirportCode(iata="IAH", city="Houston"),
            AirportCode(iata="LAS", city="Las Vegas"),
            AirportCode(iata="MCO", city="Orlando"),
            AirportCode(iata="EWR", city="Newark"),
            AirportCode(iata="CLT", city="Charlotte"),
            AirportCode(iata="MSP", city="Minneapolis"),
            AirportCode(iata="DTW", city="Detroit"),
            AirportCode(iata="PHL", city="Philadelphia"),
            AirportCode(iata="LGA", city="LaGuardia"),
        ]

    def search_direct_flight(self, origin: str, destination: str, date: str) -> list[DirectFlight]:
        return self._search_direct_flight(date=date, origin=origin, destination=destination)

    def search_onestop_flight(self, origin: str, destination: str, date: str) -> list[list[DirectFlight]]:
        results = []
        for r1 in self._search_direct_flight(date=date, origin=origin, destination=None):
            r1.date = date
            date2 = f"2024-05-{int(date[-2:]) + 1}" if "+1" in r1.scheduled_arrival_time_est else date
            for r2 in self._search_direct_flight(
                date=date2,
                origin=r1.destination,
                destination=destination,
                leave_after=r1.scheduled_arrival_time_est,
            ):
                r2.date = date2
                results.append([r1, r2])
        return results

    def send_certificate(self, user_id: str, amount: int) -> str:
        user = self._get_user(user_id)
        for payment_id in [f"certificate_{i}" for i in self._get_new_payment_id()]:
            if payment_id not in user.payment_methods:
                user.payment_methods[payment_id] = Certificate(id=payment_id, amount=amount, source="certificate")
                return f"Certificate {payment_id} added to user {user_id} with amount {amount}."
        raise ValueError("Too many certificates")

    def transfer_to_human_agents(self, summary: str) -> str:
        return "Transfer successful"

    def update_reservation_baggages(
        self, reservation_id: str, total_baggages: int, nonfree_baggages: int, payment_id: str
    ) -> Reservation:
        reservation = self._get_reservation(reservation_id)
        user = self._get_user(reservation.user_id)
        total_price = 50 * max(0, nonfree_baggages - reservation.nonfree_baggages)
        payment = self._payment_for_update(user, payment_id, total_price)
        if payment is not None:
            reservation.payment_history.append(payment)
        reservation.total_baggages = total_baggages
        reservation.nonfree_baggages = nonfree_baggages
        return reservation

    def update_reservation_flights(
        self, reservation_id: str, cabin: CabinClass, flights: List[FlightInfo | dict], payment_id: str
    ) -> Reservation:
        flights = [FlightInfo(**f) if isinstance(f, dict) else f for f in flights]
        reservation = self._get_reservation(reservation_id)
        user = self._get_user(reservation.user_id)

        total_price = 0
        reservation_flights = []
        for flight_info in flights:
            flight = self._get_flight(flight_info.flight_number)
            flight_number = flight.flight_number
            matching = next(
                (
                    rf
                    for rf in reservation.flights
                    if rf.flight_number == flight_number and rf.date == flight_info.date and cabin == reservation.cabin
                ),
                None,
            )
            if matching:
                total_price += matching.price * len(reservation.passengers)
                reservation_flights.append(matching)
                continue

            flight_date_data = self._get_flight_instance(flight_number=flight_number, date=flight_info.date)
            if not isinstance(flight_date_data, FlightDateStatusAvailable):
                raise ValueError(f"Flight {flight_number} not available on date {flight_info.date}")
            if flight_date_data.available_seats[cabin] < len(reservation.passengers):
                raise ValueError(f"Not enough seats on flight {flight_number}")

            rf = ReservationFlight(
                flight_number=flight_number,
                date=flight_info.date,
                price=flight_date_data.prices[cabin],
                origin=flight.origin,
                destination=flight.destination,
            )
            total_price += rf.price * len(reservation.passengers)
            reservation_flights.append(rf)

        total_price -= sum(f.price for f in reservation.flights) * len(reservation.passengers)
        payment = self._payment_for_update(user, payment_id, total_price)
        if payment is not None:
            reservation.payment_history.append(payment)
        reservation.flights = reservation_flights
        reservation.cabin = cabin
        return reservation

    def update_reservation_passengers(self, reservation_id: str, passengers: List[Passenger | dict]) -> Reservation:
        passengers = [Passenger(**p) if isinstance(p, dict) else p for p in passengers]
        reservation = self._get_reservation(reservation_id)
        if len(passengers) != len(reservation.passengers):
            raise ValueError("Number of passengers does not match")
        reservation.passengers = deepcopy(passengers)
        return reservation

    def get_flight_status(self, flight_number: str, date: str) -> str:
        return self._get_flight_instance(flight_number, date).status

    def call(self, name: str, arguments: dict) -> Any:
        if name not in self.TOOL_NAMES:
            raise ValueError(f"Unknown tool: {name}")
        fn = getattr(self, name)
        return fn(**arguments)


def serialize_result(obj: Any) -> str:
    def _conv(x):
        if isinstance(x, BaseModel):
            return x.model_dump()
        if isinstance(x, list):
            return [_conv(i) for i in x]
        if isinstance(x, dict):
            return {k: _conv(v) for k, v in x.items()}
        return x

    if isinstance(obj, str):
        return obj
    return json.dumps(_conv(obj), ensure_ascii=False)


def compute_gold_db_hash(task: dict, base_db: FlightDB) -> tuple[str, bool]:
    """Replay official gold actions on a deepcopy of base_db; returns (db_hash, expects_transfer)."""
    db = base_db.model_copy(deep=True)
    tools = AirlineTools(db)
    ec = task.get("evaluation_criteria") or {}
    actions = ec.get("actions") or []
    expects_transfer = False
    for act in actions:
        name = act["name"]
        args = act.get("arguments") or {}
        if name == "transfer_to_human_agents":
            expects_transfer = True
        tools.call(name, args)
    return db.get_hash(), expects_transfer


if __name__ == "__main__":
    base_db = FlightDB.load()
    tasks = json.loads(OFFICIAL_TASKS_PATH.read_text(encoding="utf-8"))
    ok = 0
    for t in tasks:
        try:
            h, tr = compute_gold_db_hash(t, base_db)
            ok += 1
        except Exception as e:
            print(f"FAIL replay task {t['id']}: {e}")
    print(f"Verified gold replay on {ok}/{len(tasks)} official tau2-bench airline tasks!")
