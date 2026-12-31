from services.checkpoints import store
from langgraph.prebuilt import create_react_agent
from app.prompts import SYSTEM_PROMPT
from tools.cart_tools import shopping_cart
from services.languages import LANGUAGES
from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig
from providers.llm import get_llm

from tools.customer_tools import CUSTOMER_TOOLS
from tools.medicine_tools import MEDICINE_TOOLS
from tools.order_tools import ORDER_TOOLS
from tools.pharmacy_tools import PHARMACY_TOOLS
from tools.rag_tools import RAG_TOOLS

llm = get_llm()

memory = store.saver

TOOLS = (
    CUSTOMER_TOOLS
    + MEDICINE_TOOLS
    + ORDER_TOOLS
    + PHARMACY_TOOLS
    + RAG_TOOLS
    + [shopping_cart]
)


def instructions(state, config: RunnableConfig):
    language = config["configurable"].get("language", "auto")
    policy = LANGUAGES.get(language, LANGUAGES["auto"])
    policy += """ Translate tool responses into the selected language. Preserve product names, strengths,
    units, manufacturer names, prices and order IDs. Use English catalog spellings in searches.
    For a cart or multi-product request, use search_medicine for each product. Resolve ambiguous
    variants with the customer, then call shopping_cart with the exact catalog IDs and total units.
    Never split a multi-product request into individual reservations. Cart prices are in paise,
    100 paise = one rupee. A cart is not reserved.
    For refill or restock alerts, direct the user to Medicines on the website to opt in.
    For prescription photos direct them to Prescription on the website for pharmacist review.
    Never claim an alert, upload or reservation succeeded without a tool confirming it."""
    if config["configurable"].get("thread_id", "").startswith("call-"):
        policy += """ This is a phone call. Use shopping_cart for all new reservations.
        Register the caller's own number if needed. After adding items, tell the caller to press
        2 to hear the exact cart, then 1 after playback to confirm. Never submit a phone cart
        by voice. Only the keypad handles checkout. Do not call reserve_medicine."""
    elif config["configurable"].get("thread_id", "").startswith("web-"):
        policy += """ For all website reservations, including single items, use shopping_cart.
        Ask the user to review and confirm their cart on the website. Contact details are
        collected at checkout. Do not call reserve_medicine or ask for contact details in chat."""
    return [SystemMessage(content=SYSTEM_PROMPT + "\n" + policy), *state["messages"]]


agent = create_react_agent(
    model=llm, tools=TOOLS, checkpointer=memory, prompt=instructions
)
