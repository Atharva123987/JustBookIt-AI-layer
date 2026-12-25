from fastapi import APIRouter, Query,Request, Header,HTTPException
from agent import process_query,generate_embeddings
from orchastrator import cancel_booking, search_page
from typing import Optional
router = APIRouter()
import json
@router.get("/health")
def health_check():
    return {"status": "healthy"}

@router.post("/query")
async def ai_query(
    request: Request,
    q: str = Query(..., description="User's natural language query"),
    authorization: Optional[str] = Header(None),
    device_id: Optional[str] = Header(None, alias="X-Device-Id"),
):
    if not authorization:
        raise HTTPException(status_code=401, detail="Authorization token missing")
    if not device_id:
        raise HTTPException(status_code=400, detail="X-Device-Id header missing")

    token = "test"

    # 👇 safely get body (optional)
    raw_body = await request.body()
    body = json.loads(raw_body) if raw_body else {}

    return await process_query(q, token, body,device_id)

@router.get("/movies")
def more_movies(
    last_id: str = Query(..., alias="lastId"),
    search_text: Optional[str] = Query(None, alias="searchText"),
):
    """The next page of a movie list already shown in the chat."""
    return search_page(search_text, last_id)


@router.post("/bookings/{booking_id}/cancel")
def cancel(booking_id: str):
    """Release an unpaid booking after the user leaves the payment page. Returns the
    booking as it ends up, which is "confirmed" if it was already paid."""
    status, res = cancel_booking(booking_id)
    if status != 200:
        raise HTTPException(status_code=404 if status == 404 else 502, detail="Booking could not be cancelled")
    return res


@router.patch("/embeddings")
async def generate_movie_embeddings():
    try:
        count = await generate_embeddings()
        return {"message":f"Embeddings generated for {count} movies"}
    except Exception as e:
        return f"⚠️ Error: {e}"