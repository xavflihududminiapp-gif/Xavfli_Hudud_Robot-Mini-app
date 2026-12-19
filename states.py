from aiogram.fsm.state import State, StatesGroup


class AddVideo(StatesGroup):
    kind = State()
    cover = State()
    caption = State()
    description = State()
    teaser = State()
    quality = State()
    quality_file = State()
    models = State()
    studio = State()
    finish = State()


class AddModel(StatesGroup):
    photo = State()
    name = State()
    gender = State()
    bio = State()


class DeleteModel(StatesGroup):
    name = State()
    confirm = State()


class AddStudio(StatesGroup):
    logo = State()
    name = State()
    bio = State()


class DeleteStudio(StatesGroup):
    name = State()
    confirm = State()


class DeleteVideo(StatesGroup):
    link = State()
    confirm = State()


class TopUp(StatesGroup):
    amount = State()
    receipt = State()


class Settings(StatesGroup):
    card = State()
    vip_price = State()
    info = State()
    referral = State()
    admin_link = State()
    banner = State()
    banner_ask = State()
    banner_text = State()
    banner_url = State()
    mandatory_channel = State()
    special_channel = State()


class UserAdmin(StatesGroup):
    user_id = State()
    add_amount = State()
    message = State()
    admin_permissions = State()
    reject_reason = State()
    confirm_balance = State()


class Reply(StatesGroup):
    text = State()


class Broadcast(StatesGroup):
    content = State()
    button_url = State()
    like_layout = State()
    audience = State()


class Gift(StatesGroup):
    gift_type = State()
    tariff = State()
    amount = State()
    winners = State()
    confirm = State()

